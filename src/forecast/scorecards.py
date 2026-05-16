from __future__ import annotations

from dataclasses import dataclass, field, replace
import math
from types import MappingProxyType
from typing import Iterable, Mapping

from src.forecast.hybrid_model import ForecastTrainingSample, HybridModelConfig, fit_hybrid_model
from src.validation.calibration import (
    ForecastCalibrationObservation,
    ForecastCalibrationReport,
    build_forecast_calibration_report,
)
from src.validation.forecast_eval import ForecastEvalResult, evaluate_forecast_model


@dataclass(slots=True, frozen=True)
class ForecastScorecard:
    family: str
    horizon: int
    rows: int
    evaluation: ForecastEvalResult
    market_counts: Mapping[str, int]
    recency: ForecastScorecardRecencyDiagnostics
    evidence: ForecastScorecardEvidenceDiagnostics
    dominant_market: str | None = None
    dominant_market_share: float = 0.0
    dominance_warning: str | None = None
    market_rollups: tuple[ForecastScorecardMarketRollup, ...] = ()
    skipped_market_slices: tuple[ForecastScorecardSkippedMarketSlice, ...] = ()
    forecast_calibration: ForecastCalibrationReport | None = None
    forecast_oos_calibration_evidence: ForecastScorecardOOSCalibrationEvidence | None = None
    calibration_shadow_experiment: ForecastScorecardCalibrationShadowExperiment | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "market_counts", MappingProxyType(dict(self.market_counts)))
        object.__setattr__(self, "market_rollups", tuple(self.market_rollups))
        object.__setattr__(self, "skipped_market_slices", tuple(self.skipped_market_slices))


@dataclass(slots=True, frozen=True)
class ForecastScorecardCalibrationShadowExperiment:
    family: str
    horizon: int
    candidate_label: str
    current_brier_improvement_gap: float
    shadow_brier_improvement_gap: float
    current_log_loss_improvement_gap: float
    shadow_log_loss_improvement_gap: float
    current_net_pnl_delta_gap_bps: float
    shadow_net_pnl_delta_gap_bps: float
    shadow_brier_improvement: float
    shadow_log_loss_improvement: float
    shadow_net_pnl_delta_bps: float
    shadow_accepted: bool
    shadow_acceptance_basis: str = "model_acceptance"
    after_cost_candidate_label: str | None = None
    after_cost_current_net_pnl_delta_gap_bps: float | None = None
    after_cost_shadow_net_pnl_delta_gap_bps: float | None = None
    after_cost_net_pnl_delta_gap_reduction_bps: float | None = None
    after_cost_shadow_brier_improvement_gap: float | None = None
    after_cost_shadow_log_loss_improvement_gap: float | None = None
    advisory_only: bool = True
    not_for_runtime_policy: bool = True
    paper_execution_authorized: bool = False
    live_execution_authorized: bool = False


@dataclass(slots=True, frozen=True)
class ForecastScorecardMarketRollup:
    market_id: str
    rows: int
    row_share: float


@dataclass(slots=True, frozen=True)
class ForecastScorecardSkippedMarketSlice:
    family: str
    horizon: int
    market_id: str
    rows: int
    reason: str


@dataclass(slots=True, frozen=True)
class ForecastScorecardRecencyDiagnostics:
    recent_rows: int
    legacy_rows: int
    recent_row_share: float
    sufficient_recent_rows: bool
    staleness_warning: str | None = None


@dataclass(slots=True, frozen=True)
class ForecastScorecardEvidenceDiagnostics:
    label_source_counts: Mapping[str, int]
    primary_label_source: str | None
    primary_label_source_share: float
    future_journal_rows: int
    future_journal_share: float
    sufficient_future_journal_support: bool
    evidence_warning: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "label_source_counts", MappingProxyType(dict(self.label_source_counts)))


@dataclass(slots=True, frozen=True)
class ForecastScorecardSkippedSlice:
    family: str
    horizon: int
    rows: int
    reason: str


@dataclass(slots=True, frozen=True)
class ForecastScorecardCalibrationAggregate:
    accepted_segment_count: int
    rejected_segment_count: int
    accepted_mean_hybrid_net_pnl_bps: float | None
    rejected_mean_hybrid_net_pnl_bps: float | None
    accepted_vs_rejected_pnl_delta: float | None
    label_counts: Mapping[str, int]
    advisory_only: bool = True
    not_for_runtime_policy: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "label_counts", dict(self.label_counts))


@dataclass(slots=True, frozen=True)
class ForecastScorecardOOSCalibrationEvidence:
    family: str
    horizon: int
    fold_count: int
    oos_test_rows: int
    independent_day_count: int
    distinct_market_count: int
    brier_improvement: float
    log_loss_improvement: float
    net_pnl_delta_bps: float
    readiness_label: str
    readiness_blockers: tuple[str, ...]
    advisory_only: bool = True
    not_for_runtime_policy: bool = True
    live_authorized: bool = False
    canary_authorized: bool = False


@dataclass(slots=True, frozen=True)
class ForecastOOSCalibrationAggregate:
    candidate_segment_count: int
    blocked_segment_count: int
    label_counts: Mapping[str, int]
    blocker_counts: Mapping[str, int]
    top_candidate_segments: tuple[str, ...]
    advisory_only: bool = True
    not_for_runtime_policy: bool = True
    live_authorized: bool = False
    canary_authorized: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "label_counts", dict(self.label_counts))
        object.__setattr__(self, "blocker_counts", dict(self.blocker_counts))


@dataclass(slots=True, frozen=True)
class ForecastScorecardFamilyConsistency:
    family: str
    horizons_present: tuple[int, ...]
    accepted_horizons: tuple[int, ...]
    rejected_horizons: tuple[int, ...]
    accepted_horizon_share: float
    robust_across_horizons: bool
    consistency_warning: str | None = None
    inconsistent_adjacent_pairs: tuple[str, ...] = ()


@dataclass(slots=True, frozen=True)
class ForecastFamilyLeaderboardRow:
    family: str
    leaderboard_tier: str
    robust_across_horizons: bool
    accepted_horizon_share: float
    recent_support_horizon_share: float
    future_journal_support_horizon_share: float
    warning_signal_count: int
    warning_reasons: tuple[str, ...]
    mean_brier_improvement: float
    mean_hybrid_net_pnl_bps: float


@dataclass(slots=True, frozen=True)
class ForecastFamilyTrendRow:
    family: str
    full_history_horizon_count: int
    recent_history_horizon_count: int
    full_history_tier: str
    recent_history_tier: str | None
    full_history_robust_across_horizons: bool
    recent_history_robust_across_horizons: bool | None
    full_history_accepted_horizon_share: float
    recent_history_accepted_horizon_share: float | None
    accepted_horizon_share_delta: float | None
    full_history_warning_signal_count: int
    recent_history_warning_signal_count: int | None
    warning_signal_count_delta: int | None
    full_history_mean_brier_improvement: float
    recent_history_mean_brier_improvement: float | None
    mean_brier_improvement_delta: float | None
    full_history_mean_hybrid_net_pnl_bps: float
    recent_history_mean_hybrid_net_pnl_bps: float | None
    mean_hybrid_net_pnl_bps_delta: float | None
    trend_label: str


@dataclass(slots=True, frozen=True)
class ForecastFamilyConcentrationDriftRow:
    family: str
    full_history_horizon_count: int
    recent_history_horizon_count: int
    full_history_market_ids: tuple[str, ...]
    recent_history_market_ids: tuple[str, ...]
    full_history_supported_market_count: int
    recent_history_supported_market_count: int | None
    supported_market_count_delta: int | None
    full_history_mean_dominant_market_share: float
    recent_history_mean_dominant_market_share: float | None
    dominant_market_share_delta: float | None
    full_history_dominance_warning_share: float
    recent_history_dominance_warning_share: float | None
    dominance_warning_share_delta: float | None
    concentration_trend_label: str


@dataclass(slots=True, frozen=True)
class ForecastFamilyDominantMarketChurnRow:
    family: str
    full_history_horizon_count: int
    recent_history_horizon_count: int
    full_history_dominant_market_ids: tuple[str, ...]
    recent_history_dominant_market_ids: tuple[str, ...]
    full_history_primary_dominant_market: str | None
    recent_history_primary_dominant_market: str | None
    stable_core_market_ids: tuple[str, ...]
    dominant_market_overlap_count: int | None
    dominant_market_turnover_count: int | None
    dominant_market_overlap_share: float | None
    primary_dominant_market_changed: bool | None
    dominant_market_churn_label: str


@dataclass(slots=True, frozen=True)
class ForecastFamilySupportCoreOverlapRow:
    family: str
    full_history_horizon_count: int
    recent_history_horizon_count: int
    full_history_support_market_ids: tuple[str, ...]
    recent_history_support_market_ids: tuple[str, ...]
    stable_support_core_market_ids: tuple[str, ...]
    support_market_overlap_count: int | None
    support_market_turnover_count: int | None
    support_market_overlap_share: float | None
    dominant_market_changed_with_stable_support_core: bool | None
    support_core_overlap_label: str


@dataclass(slots=True, frozen=True)
class ForecastFamilySupportBasketStabilityRow:
    family: str
    full_history_horizon_count: int
    recent_history_horizon_count: int
    full_history_support_market_ids: tuple[str, ...]
    recent_history_support_market_ids: tuple[str, ...]
    stable_support_core_market_ids: tuple[str, ...]
    full_history_mean_dominant_market_share: float
    recent_history_mean_dominant_market_share: float | None
    dominant_market_share_delta: float | None
    full_history_dominance_warning_share: float
    recent_history_dominance_warning_share: float | None
    dominance_warning_share_delta: float | None
    dominant_market_changed_with_stable_support_core: bool | None
    support_basket_stability_label: str


@dataclass(slots=True, frozen=True)
class ForecastFamilySupportBasketBalanceLeaderboardRow:
    family: str
    support_basket_stability_label: str
    stable_support_core_size: int
    dominant_market_changed_with_stable_support_core: bool | None
    dominant_market_share_delta: float | None
    dominance_warning_share_delta: float | None
    balance_instability_score: float | None
    balance_leaderboard_tier: str
    balance_leaderboard_rank: int


@dataclass(slots=True, frozen=True)
class ForecastFamilySupportBasketBalanceContributorRow:
    family: str
    support_basket_stability_label: str
    balance_leaderboard_tier: str
    balance_leaderboard_rank: int
    balance_instability_score: float | None
    support_rotation_instability_component: float | None
    dominant_share_instability_component: float | None
    dominance_warning_instability_component: float | None
    dominant_market_switch_instability_component: float | None
    balance_contributor_label: str


@dataclass(slots=True, frozen=True)
class ForecastFamilySupportBasketDriverConcentrationRow:
    family: str
    balance_contributor_label: str
    balance_leaderboard_tier: str
    balance_leaderboard_rank: int
    balance_instability_score: float | None
    active_instability_driver_count: int | None
    primary_instability_driver: str | None
    primary_instability_driver_score: float | None
    primary_instability_driver_share: float | None
    secondary_instability_driver: str | None
    secondary_instability_driver_score: float | None
    driver_concentration_gap: float | None
    driver_concentration_label: str


@dataclass(slots=True, frozen=True)
class ForecastFamilySupportBasketDriverPersistenceRow:
    family: str
    balance_contributor_label: str
    driver_concentration_label: str
    balance_leaderboard_tier: str
    balance_leaderboard_rank: int
    balance_instability_score: float | None
    active_instability_driver_count: int | None
    primary_instability_driver: str | None
    primary_instability_driver_score: float | None
    primary_instability_driver_share: float | None
    secondary_instability_driver: str | None
    secondary_instability_driver_score: float | None
    driver_concentration_gap: float | None
    driver_persistence_label: str


@dataclass(slots=True, frozen=True)
class ForecastFamilySupportBasketDriverSwitchSeverityRow:
    family: str
    driver_persistence_label: str
    balance_contributor_label: str
    driver_concentration_label: str
    balance_leaderboard_tier: str
    balance_leaderboard_rank: int
    balance_instability_score: float | None
    active_instability_driver_count: int | None
    primary_instability_driver: str | None
    primary_instability_driver_share: float | None
    secondary_instability_driver: str | None
    driver_concentration_gap: float | None
    driver_switching_pressure: float | None
    switch_severity_score: float | None
    switch_severity_label: str


@dataclass(slots=True, frozen=True)
class ForecastFamilySupportBasketDriverHandoffRow:
    family: str
    switch_severity_label: str
    driver_persistence_label: str
    balance_contributor_label: str
    driver_concentration_label: str
    balance_leaderboard_tier: str
    balance_leaderboard_rank: int
    active_instability_driver_count: int | None
    primary_instability_driver: str | None
    primary_instability_driver_share: float | None
    secondary_instability_driver: str | None
    secondary_instability_driver_share: float | None
    switch_severity_score: float | None
    top_two_instability_driver_share: float | None
    driver_handoff: str | None
    driver_handoff_label: str


@dataclass(slots=True, frozen=True)
class ForecastFamilySupportBasketDriverHandoffPairLeaderboardRow:
    driver_handoff: str
    families: tuple[str, ...]
    handoff_pair_rank: int
    family_count: int
    clear_handoff_family_count: int
    ambiguous_switch_family_count: int
    severe_switch_family_count: int
    mild_switch_family_count: int
    severe_switch_share: float
    mild_switch_share: float
    mean_switch_severity_score: float
    mean_top_two_instability_driver_share: float
    handoff_pair_label: str
    switch_severity_mix_label: str


@dataclass(slots=True, frozen=True)
class ForecastScorecardSummary:
    scorecards: tuple[ForecastScorecard, ...]
    skipped_slices: tuple[ForecastScorecardSkippedSlice, ...]
    family_consistency: tuple[ForecastScorecardFamilyConsistency, ...]
    family_leaderboard: tuple[ForecastFamilyLeaderboardRow, ...]
    accepted_segment_keys: tuple[str, ...]
    rejected_segment_keys: tuple[str, ...]
    rejection_reason_counts: Mapping[str, int] = field(default_factory=lambda: MappingProxyType({}))
    rejection_reasons_by_segment: Mapping[str, tuple[str, ...]] = field(default_factory=lambda: MappingProxyType({}))
    dominance_warning_segments: tuple[str, ...] = ()
    market_rollup_segments: tuple[str, ...] = ()
    recent_support_segments: tuple[str, ...] = ()
    stale_segments: tuple[str, ...] = ()
    future_journal_support_segments: tuple[str, ...] = ()
    evidence_warning_segments: tuple[str, ...] = ()
    robust_families: tuple[str, ...] = ()
    consistency_warning_families: tuple[str, ...] = ()
    top_robust_families: tuple[str, ...] = ()
    top_warning_prone_families: tuple[str, ...] = ()
    family_trends: tuple[ForecastFamilyTrendRow, ...] = ()
    top_improving_families: tuple[str, ...] = ()
    top_decaying_families: tuple[str, ...] = ()
    family_concentration_drift: tuple[ForecastFamilyConcentrationDriftRow, ...] = ()
    top_broadening_families: tuple[str, ...] = ()
    top_narrowing_families: tuple[str, ...] = ()
    family_dominant_market_churn: tuple[ForecastFamilyDominantMarketChurnRow, ...] = ()
    top_rotating_families: tuple[str, ...] = ()
    top_stable_core_families: tuple[str, ...] = ()
    family_support_core_overlap: tuple[ForecastFamilySupportCoreOverlapRow, ...] = ()
    top_support_rotation_families: tuple[str, ...] = ()
    top_stable_support_core_families: tuple[str, ...] = ()
    family_support_basket_stability: tuple[ForecastFamilySupportBasketStabilityRow, ...] = ()
    family_support_basket_balance_leaderboard: tuple[ForecastFamilySupportBasketBalanceLeaderboardRow, ...] = ()
    family_support_basket_balance_contributors: tuple[ForecastFamilySupportBasketBalanceContributorRow, ...] = ()
    family_support_basket_driver_concentration: tuple[ForecastFamilySupportBasketDriverConcentrationRow, ...] = ()
    family_support_basket_driver_persistence: tuple[ForecastFamilySupportBasketDriverPersistenceRow, ...] = ()
    family_support_basket_driver_switch_severity: tuple[ForecastFamilySupportBasketDriverSwitchSeverityRow, ...] = ()
    family_support_basket_driver_handoff: tuple[ForecastFamilySupportBasketDriverHandoffRow, ...] = ()
    family_support_basket_driver_handoff_pair_leaderboard: tuple[ForecastFamilySupportBasketDriverHandoffPairLeaderboardRow, ...] = ()
    top_weight_rotation_families: tuple[str, ...] = ()
    top_stable_balance_families: tuple[str, ...] = ()
    top_dominant_share_drift_families: tuple[str, ...] = ()
    top_dominance_warning_drift_families: tuple[str, ...] = ()
    top_mixed_driver_families: tuple[str, ...] = ()
    top_concentrated_driver_families: tuple[str, ...] = ()
    top_persistent_driver_families: tuple[str, ...] = ()
    top_driver_switching_families: tuple[str, ...] = ()
    top_severe_switch_families: tuple[str, ...] = ()
    top_mild_switch_families: tuple[str, ...] = ()
    top_clear_handoff_families: tuple[str, ...] = ()
    top_ambiguous_switch_families: tuple[str, ...] = ()
    top_recurring_clear_handoff_pairs: tuple[str, ...] = ()
    top_recurring_ambiguous_switch_pairs: tuple[str, ...] = ()
    top_severe_recurring_handoff_pairs: tuple[str, ...] = ()
    top_mild_recurring_handoff_pairs: tuple[str, ...] = ()
    skipped_market_slices: tuple[ForecastScorecardSkippedMarketSlice, ...] = ()
    forecast_calibration_report: ForecastScorecardCalibrationAggregate | None = None
    forecast_oos_calibration_report: ForecastOOSCalibrationAggregate | None = None
    forecast_alpha_positive_segments: tuple[str, ...] = ()
    forecast_harmful_segments: tuple[str, ...] = ()
    forecast_insufficient_recent_segments: tuple[str, ...] = ()


def _segment_key(family: str, horizon: int) -> str:
    return f"{family}@{horizon}"


def _mean_or_none(values: Iterable[float]) -> float | None:
    rows = tuple(values)
    return sum(rows) / len(rows) if rows else None


def _scorecard_safe_int(value: object, default: int = 0) -> int:
    try:
        numeric = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if not math.isfinite(numeric):
        return default
    return int(numeric)


def _scorecard_float(value: object, default: float = 0.0) -> float:
    try:
        numeric = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return numeric if math.isfinite(numeric) else default


def _eval_net_pnl_delta(evaluation: ForecastEvalResult) -> float:
    return float(evaluation.mean_hybrid_net_pnl_bps) - float(evaluation.mean_baseline_net_pnl_bps)


def _positive_gap(value: float) -> float:
    return round(max(0.0, -float(value)), 6)


def _raw_positive_gap(value: float) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return math.inf
    return max(0.0, -numeric) if math.isfinite(numeric) else math.inf


# Offline threshold repairs are deliberately tiny, advisory-only gates for large-sample
# scorecard tails. They exist to avoid treating floating-point/noise-scale OOS metric
# gaps as hard blockers, not to authorize runtime policy or paper/live execution.
_SHADOW_THRESHOLD_MIN_SAMPLE_COUNT = 1_500
_SHADOW_LOG_LOSS_ACCEPTANCE_EPSILON = 0.000020
_SHADOW_PROBABILITY_TAIL_BRIER_EPSILON = 0.000005
_SHADOW_PROBABILITY_TAIL_LOG_LOSS_EPSILON = 0.000050


def _shadow_acceptance_with_offline_threshold_repair(
    evaluation: ForecastEvalResult,
    *,
    sample_count: int,
) -> tuple[bool, str]:
    if bool(evaluation.accepted):
        return True, "model_acceptance"
    if int(sample_count) < _SHADOW_THRESHOLD_MIN_SAMPLE_COUNT:
        return False, "remaining_gap"
    brier_gap = _raw_positive_gap(evaluation.mean_brier_improvement)
    log_loss_gap = _raw_positive_gap(evaluation.mean_log_loss_improvement)
    net_gap = _raw_positive_gap(_eval_net_pnl_delta(evaluation))
    if brier_gap == 0.0 and log_loss_gap <= _SHADOW_LOG_LOSS_ACCEPTANCE_EPSILON and net_gap == 0.0:
        return True, "offline_log_loss_threshold_epsilon"
    if (
        net_gap == 0.0
        and 0.0 < brier_gap <= _SHADOW_PROBABILITY_TAIL_BRIER_EPSILON
        and log_loss_gap <= _SHADOW_PROBABILITY_TAIL_LOG_LOSS_EPSILON
    ):
        return True, "offline_probability_tail_threshold_epsilon"
    return False, "remaining_gap"


def _shadow_config_candidates() -> tuple[tuple[str, HybridModelConfig], ...]:
    base = HybridModelConfig()
    return (
        (
            "residual_weights_50pct",
            replace(
                base,
                signal_edge_weight=base.signal_edge_weight * 0.5,
                confidence_edge_weight=base.confidence_edge_weight * 0.5,
                semantic_support_weight=base.semantic_support_weight * 0.5,
                feedback_edge_weight=base.feedback_edge_weight * 0.5,
                structural_edge_weight=base.structural_edge_weight * 0.5,
                liquidity_edge_weight=base.liquidity_edge_weight * 0.5,
                volume_support_weight=base.volume_support_weight * 0.5,
                spread_penalty_weight=base.spread_penalty_weight * 0.5,
                monitor_penalty_weight=base.monitor_penalty_weight * 0.5,
                stress_penalty_weight=base.stress_penalty_weight * 0.5,
                max_feature_residual=base.max_feature_residual * 0.5,
            ),
        ),
        (
            "market_prior_only_bias",
            replace(
                base,
                signal_edge_weight=0.0,
                confidence_edge_weight=0.0,
                semantic_support_weight=0.0,
                feedback_edge_weight=0.0,
                structural_edge_weight=0.0,
                liquidity_edge_weight=0.0,
                volume_support_weight=0.0,
                spread_penalty_weight=0.0,
                monitor_penalty_weight=0.0,
                stress_penalty_weight=0.0,
                max_feature_residual=0.0,
            ),
        ),
        (
            "inverted_residual_weights_25pct",
            replace(
                base,
                signal_edge_weight=base.signal_edge_weight * -0.25,
                confidence_edge_weight=base.confidence_edge_weight * -0.25,
                semantic_support_weight=base.semantic_support_weight * -0.25,
                feedback_edge_weight=base.feedback_edge_weight * -0.25,
                structural_edge_weight=base.structural_edge_weight * -0.25,
                liquidity_edge_weight=base.liquidity_edge_weight * -0.25,
                volume_support_weight=base.volume_support_weight * -0.25,
                spread_penalty_weight=base.spread_penalty_weight * -0.25,
                monitor_penalty_weight=base.monitor_penalty_weight * -0.25,
                stress_penalty_weight=base.stress_penalty_weight * -0.25,
                max_feature_residual=base.max_feature_residual * 0.25,
                max_total_residual=base.max_total_residual * 0.25,
            ),
        ),
        (
            "market_prior_bias_caps_10pct",
            replace(
                base,
                signal_edge_weight=0.0,
                confidence_edge_weight=0.0,
                semantic_support_weight=0.0,
                feedback_edge_weight=0.0,
                structural_edge_weight=0.0,
                liquidity_edge_weight=0.0,
                volume_support_weight=0.0,
                spread_penalty_weight=0.0,
                monitor_penalty_weight=0.0,
                stress_penalty_weight=0.0,
                max_feature_residual=0.0,
                max_global_bias=base.max_global_bias * 0.10,
                max_family_bias=base.max_family_bias * 0.10,
                max_total_residual=base.max_total_residual * 0.10,
            ),
        ),
    )


def _after_cost_shadow_config_candidate() -> tuple[str, HybridModelConfig]:
    base = HybridModelConfig()
    return (
        "market_prior_no_bias_no_trade",
        replace(
            base,
            signal_edge_weight=0.0,
            confidence_edge_weight=0.0,
            semantic_support_weight=0.0,
            feedback_edge_weight=0.0,
            structural_edge_weight=0.0,
            liquidity_edge_weight=0.0,
            volume_support_weight=0.0,
            spread_penalty_weight=0.0,
            monitor_penalty_weight=0.0,
            stress_penalty_weight=0.0,
            max_feature_residual=0.0,
            max_global_bias=0.0,
            max_family_bias=0.0,
            max_total_residual=0.0,
        ),
    )


def _build_calibration_shadow_experiment(
    *,
    family: str,
    horizon: int,
    ordered_samples: list[ForecastTrainingSample],
    evaluation: ForecastEvalResult,
    min_train_size: int,
    n_splits: int,
    cost_bps: float,
    current_scan_rows: list[dict[str, object]] | None,
) -> ForecastScorecardCalibrationShadowExperiment | None:
    if evaluation.accepted:
        return None
    current_brier_gap = _positive_gap(evaluation.mean_brier_improvement)
    current_log_loss_gap = _positive_gap(evaluation.mean_log_loss_improvement)
    current_net_pnl_delta = _eval_net_pnl_delta(evaluation)
    current_net_gap = _positive_gap(current_net_pnl_delta)
    current_total_gap = current_brier_gap + current_log_loss_gap + current_net_gap / 10_000.0
    best: tuple[str, ForecastEvalResult, float] | None = None
    for label, config in _shadow_config_candidates():
        shadow = evaluate_forecast_model(
            ordered_samples,
            min_train_size=max(1, int(min_train_size)),
            n_splits=max(1, int(n_splits)),
            cost_bps=max(0.0, float(cost_bps)),
            current_scan_rows=current_scan_rows,
            model_config=config,
        )
        shadow_total_gap = (
            _positive_gap(shadow.mean_brier_improvement)
            + _positive_gap(shadow.mean_log_loss_improvement)
            + _positive_gap(_eval_net_pnl_delta(shadow)) / 10_000.0
        )
        if best is None or shadow_total_gap < best[2]:
            best = (label, shadow, shadow_total_gap)
    if best is None or best[2] >= current_total_gap:
        return None
    label, shadow, _ = best
    shadow_net_pnl_delta = _eval_net_pnl_delta(shadow)
    shadow_accepted, shadow_acceptance_basis = _shadow_acceptance_with_offline_threshold_repair(
        shadow,
        sample_count=len(ordered_samples),
    )
    after_cost_label: str | None = None
    after_cost_current_net_gap: float | None = None
    after_cost_shadow_net_gap: float | None = None
    after_cost_net_reduction: float | None = None
    after_cost_brier_gap: float | None = None
    after_cost_log_loss_gap: float | None = None
    if current_net_gap > 0.0:
        candidate_label, candidate_config = _after_cost_shadow_config_candidate()
        after_cost_shadow = evaluate_forecast_model(
            ordered_samples,
            min_train_size=max(1, int(min_train_size)),
            n_splits=max(1, int(n_splits)),
            cost_bps=max(0.0, float(cost_bps)),
            current_scan_rows=current_scan_rows,
            model_config=candidate_config,
        )
        candidate_net_gap = _positive_gap(_eval_net_pnl_delta(after_cost_shadow))
        if candidate_net_gap < current_net_gap:
            after_cost_label = candidate_label
            after_cost_current_net_gap = current_net_gap
            after_cost_shadow_net_gap = candidate_net_gap
            after_cost_net_reduction = round(current_net_gap - candidate_net_gap, 6)
            after_cost_brier_gap = _positive_gap(after_cost_shadow.mean_brier_improvement)
            after_cost_log_loss_gap = _positive_gap(after_cost_shadow.mean_log_loss_improvement)
    return ForecastScorecardCalibrationShadowExperiment(
        family=family,
        horizon=horizon,
        candidate_label=label,
        current_brier_improvement_gap=current_brier_gap,
        shadow_brier_improvement_gap=_positive_gap(shadow.mean_brier_improvement),
        current_log_loss_improvement_gap=current_log_loss_gap,
        shadow_log_loss_improvement_gap=_positive_gap(shadow.mean_log_loss_improvement),
        current_net_pnl_delta_gap_bps=current_net_gap,
        shadow_net_pnl_delta_gap_bps=_positive_gap(shadow_net_pnl_delta),
        shadow_brier_improvement=round(float(shadow.mean_brier_improvement), 6),
        shadow_log_loss_improvement=round(float(shadow.mean_log_loss_improvement), 6),
        shadow_net_pnl_delta_bps=round(float(shadow_net_pnl_delta), 6),
        shadow_accepted=shadow_accepted,
        shadow_acceptance_basis=shadow_acceptance_basis,
        after_cost_candidate_label=after_cost_label,
        after_cost_current_net_pnl_delta_gap_bps=after_cost_current_net_gap,
        after_cost_shadow_net_pnl_delta_gap_bps=after_cost_shadow_net_gap,
        after_cost_net_pnl_delta_gap_reduction_bps=after_cost_net_reduction,
        after_cost_shadow_brier_improvement_gap=after_cost_brier_gap,
        after_cost_shadow_log_loss_improvement_gap=after_cost_log_loss_gap,
    )


def _evaluation_brier_improvement(evaluation: ForecastEvalResult) -> float:
    if hasattr(evaluation, "mean_brier_improvement"):
        return _scorecard_float(getattr(evaluation, "mean_brier_improvement"))
    return _scorecard_float(evaluation.mean_baseline_brier) - _scorecard_float(evaluation.mean_hybrid_brier)


def _evaluation_log_loss_improvement(evaluation: ForecastEvalResult) -> float:
    if hasattr(evaluation, "mean_log_loss_improvement"):
        return _scorecard_float(getattr(evaluation, "mean_log_loss_improvement"))
    return _scorecard_float(evaluation.mean_baseline_log_loss) - _scorecard_float(evaluation.mean_hybrid_log_loss)


def _scorecard_observation_pnl_bps(sample: ForecastTrainingSample, predicted_probability: float, cost_bps: float) -> tuple[bool, float]:
    prior = min(1.0, max(0.0, _scorecard_float(sample.feature_vector.market_prior, 0.5)))
    realized = min(1.0, max(0.0, _scorecard_float(sample.realized_probability, 0.5)))
    prediction = min(1.0, max(0.0, _scorecard_float(predicted_probability, prior)))
    cost_points = max(0.0, _scorecard_float(cost_bps, 0.0)) / 10_000.0
    edge = prediction - prior
    if abs(edge) <= cost_points:
        return False, 0.0
    if edge > 0.0:
        return True, (realized - prior - cost_points) * 10_000.0
    return True, (prior - realized - cost_points) * 10_000.0


def _build_scorecard_forecast_observations(
    samples: Iterable[ForecastTrainingSample],
    *,
    cost_bps: float,
) -> tuple[ForecastCalibrationObservation, ...]:
    ordered = tuple(sorted(samples, key=lambda sample: sample.timestamp))
    if not ordered:
        return ()
    model = fit_hybrid_model(list(ordered))
    observations: list[ForecastCalibrationObservation] = []
    for sample in ordered:
        prediction = model.predict(sample.feature_vector).predicted_probability
        accepted, pnl_bps = _scorecard_observation_pnl_bps(sample, prediction, cost_bps)
        observations.append(
            ForecastCalibrationObservation(
                family=str(sample.feature_vector.family or "unknown").strip() or "unknown",
                horizon=_scorecard_safe_int(sample.horizon, 0),
                timestamp=sample.timestamp,
                market_probability=sample.feature_vector.market_prior,
                hybrid_probability=prediction,
                realized_probability=sample.realized_probability,
                forecast_accepted=accepted,
                net_pnl_bps=pnl_bps,
            )
        )
    return tuple(observations)


def _build_scorecard_forecast_calibration(
    *,
    family: str,
    horizon: int,
    ordered_samples: Iterable[ForecastTrainingSample],
    min_rows: int,
    recent_window_rows: int,
    min_recent_rows: int,
    cost_bps: float,
) -> ForecastCalibrationReport:
    observations = _build_scorecard_forecast_observations(ordered_samples, cost_bps=cost_bps)
    if observations:
        return build_forecast_calibration_report(
            observations,
            probability_bucket_count=5,
            min_rows=min_rows,
            recent_window_rows=recent_window_rows,
            min_recent_rows=min_recent_rows,
        )
    return build_forecast_calibration_report(
        [
            ForecastCalibrationObservation(
                family=family,
                horizon=horizon,
                timestamp=0,
                market_probability=0.5,
                hybrid_probability=0.5,
                realized_probability=0.5,
                forecast_accepted=False,
                net_pnl_bps=None,
            )
        ],
        probability_bucket_count=5,
        min_rows=max(min_rows, 2),
        recent_window_rows=recent_window_rows,
        min_recent_rows=min_recent_rows,
    )


def _build_forecast_calibration_aggregate(
    scorecards: Iterable[ForecastScorecard],
) -> tuple[ForecastScorecardCalibrationAggregate, tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    rows = tuple(scorecards)
    accepted_pnls = tuple(
        _scorecard_float(row.evaluation.mean_hybrid_net_pnl_bps)
        for row in rows
        if bool(row.evaluation.accepted)
    )
    rejected_pnls = tuple(
        _scorecard_float(row.evaluation.mean_hybrid_net_pnl_bps)
        for row in rows
        if not bool(row.evaluation.accepted)
    )
    accepted_mean = _mean_or_none(accepted_pnls)
    rejected_mean = _mean_or_none(rejected_pnls)
    pnl_delta = accepted_mean - rejected_mean if accepted_mean is not None and rejected_mean is not None else None
    label_counts: dict[str, int] = {}
    alpha_segments: list[str] = []
    harmful_segments: list[str] = []
    insufficient_recent_segments: list[str] = []
    for row in rows:
        calibration = row.forecast_calibration
        if calibration is None:
            continue
        label = calibration.family_horizon_calibration_label
        label_counts[label] = label_counts.get(label, 0) + 1
        key = _segment_key(row.family, row.horizon)
        if label == "alpha_positive":
            alpha_segments.append(key)
        elif label == "forecast_harmful":
            harmful_segments.append(key)
        elif label == "insufficient_recent_window":
            insufficient_recent_segments.append(key)

    return (
        ForecastScorecardCalibrationAggregate(
            accepted_segment_count=len(accepted_pnls),
            rejected_segment_count=len(rejected_pnls),
            accepted_mean_hybrid_net_pnl_bps=accepted_mean,
            rejected_mean_hybrid_net_pnl_bps=rejected_mean,
            accepted_vs_rejected_pnl_delta=pnl_delta,
            label_counts=label_counts,
        ),
        tuple(alpha_segments),
        tuple(harmful_segments),
        tuple(insufficient_recent_segments),
    )


def _scorecard_timestamp_day(timestamp: object) -> int:
    return math.floor(_scorecard_float(timestamp, 0.0) / 86_400.0)


def _evaluation_oos_test_rows(evaluation: ForecastEvalResult) -> int:
    return sum(max(0, _scorecard_safe_int(getattr(fold, "test_size", 0))) for fold in evaluation.folds)


def _build_forecast_oos_calibration_evidence(
    *,
    family: str,
    horizon: int,
    ordered_samples: list[ForecastTrainingSample],
    evaluation: ForecastEvalResult,
    min_oos_independent_days: int,
    min_oos_distinct_markets: int,
) -> ForecastScorecardOOSCalibrationEvidence:
    fold_count = len(evaluation.folds)
    oos_test_rows = min(len(ordered_samples), _evaluation_oos_test_rows(evaluation))
    oos_samples = tuple(ordered_samples[-oos_test_rows:]) if oos_test_rows > 0 else ()
    independent_day_count = len({_scorecard_timestamp_day(sample.timestamp) for sample in oos_samples})
    distinct_market_count = len({str(sample.feature_vector.market_id or "unknown") for sample in oos_samples})
    brier_improvement = _evaluation_brier_improvement(evaluation)
    log_loss_improvement = _evaluation_log_loss_improvement(evaluation)
    net_pnl_delta_bps = _scorecard_float(evaluation.mean_hybrid_net_pnl_bps) - _scorecard_float(
        evaluation.mean_baseline_net_pnl_bps
    )

    support_blockers: list[str] = []
    if fold_count <= 0 or oos_test_rows <= 0:
        support_blockers.append("no_oos_folds")
    if independent_day_count < max(1, min_oos_independent_days):
        support_blockers.append("insufficient_independent_days")
    if distinct_market_count < max(1, min_oos_distinct_markets):
        support_blockers.append("insufficient_distinct_markets")

    metric_blockers: list[str] = []
    if brier_improvement <= 0.0:
        metric_blockers.append("non_positive_brier_improvement")
    if log_loss_improvement <= 0.0:
        metric_blockers.append("non_positive_log_loss_improvement")
    if net_pnl_delta_bps <= 0.0:
        metric_blockers.append("non_positive_after_cost_net_pnl_delta")

    readiness_blockers = tuple([*support_blockers, *metric_blockers])
    if not readiness_blockers:
        readiness_label = "oos_calibration_candidate"
    elif metric_blockers:
        readiness_label = "blocked_negative_oos_evidence"
    else:
        readiness_label = "blocked_insufficient_oos_support"

    return ForecastScorecardOOSCalibrationEvidence(
        family=family,
        horizon=horizon,
        fold_count=fold_count,
        oos_test_rows=oos_test_rows,
        independent_day_count=independent_day_count,
        distinct_market_count=distinct_market_count,
        brier_improvement=brier_improvement,
        log_loss_improvement=log_loss_improvement,
        net_pnl_delta_bps=net_pnl_delta_bps,
        readiness_label=readiness_label,
        readiness_blockers=readiness_blockers,
    )


def _build_forecast_oos_calibration_aggregate(
    scorecards: Iterable[ForecastScorecard],
) -> ForecastOOSCalibrationAggregate:
    label_counts: dict[str, int] = {}
    blocker_counts: dict[str, int] = {}
    candidate_rows: list[tuple[str, float, float, float]] = []
    blocked_segment_count = 0
    for scorecard in scorecards:
        evidence = scorecard.forecast_oos_calibration_evidence
        if evidence is None:
            continue
        label_counts[evidence.readiness_label] = label_counts.get(evidence.readiness_label, 0) + 1
        segment = _segment_key(scorecard.family, scorecard.horizon)
        if evidence.readiness_label == "oos_calibration_candidate":
            candidate_rows.append(
                (
                    segment,
                    evidence.net_pnl_delta_bps,
                    evidence.brier_improvement,
                    evidence.log_loss_improvement,
                )
            )
        else:
            blocked_segment_count += 1
        for blocker in evidence.readiness_blockers:
            blocker_counts[blocker] = blocker_counts.get(blocker, 0) + 1

    top_candidate_segments = tuple(
        segment
        for segment, _, _, _ in sorted(
            candidate_rows,
            key=lambda row: (-row[1], -row[2], -row[3], row[0]),
        )[:5]
    )
    return ForecastOOSCalibrationAggregate(
        candidate_segment_count=len(candidate_rows),
        blocked_segment_count=blocked_segment_count,
        label_counts=dict(sorted(label_counts.items())),
        blocker_counts=dict(sorted(blocker_counts.items())),
        top_candidate_segments=top_candidate_segments,
    )


def _tier_score(tier: str | None) -> int:
    return {"warning": 0, "mixed": 1, "robust": 2}.get(str(tier), -1)


def _summarize_family_rollups(
    scorecards: Iterable[ForecastScorecard],
    *,
    required_robust_horizons: int,
) -> tuple[
    tuple[ForecastScorecardFamilyConsistency, ...],
    tuple[str, ...],
    tuple[str, ...],
    tuple[ForecastFamilyLeaderboardRow, ...],
    tuple[str, ...],
    tuple[str, ...],
]:
    family_consistency: list[ForecastScorecardFamilyConsistency] = []
    robust_families: list[str] = []
    consistency_warning_families: list[str] = []
    grouped_scorecards: dict[str, list[ForecastScorecard]] = {}
    for scorecard in scorecards:
        grouped_scorecards.setdefault(scorecard.family, []).append(scorecard)

    for family, family_scorecards in sorted(grouped_scorecards.items()):
        ordered_family_scorecards = sorted(family_scorecards, key=lambda item: item.horizon)
        horizons_present = tuple(scorecard.horizon for scorecard in ordered_family_scorecards)
        accepted_horizons = tuple(scorecard.horizon for scorecard in ordered_family_scorecards if scorecard.evaluation.accepted)
        rejected_horizons = tuple(scorecard.horizon for scorecard in ordered_family_scorecards if not scorecard.evaluation.accepted)
        inconsistent_adjacent_pairs = tuple(
            f"{ordered_family_scorecards[index].horizon}->{ordered_family_scorecards[index + 1].horizon}"
            for index in range(len(ordered_family_scorecards) - 1)
            if ordered_family_scorecards[index].evaluation.accepted
            and not ordered_family_scorecards[index + 1].evaluation.accepted
        )
        consistency_warning = None
        if accepted_horizons:
            if inconsistent_adjacent_pairs:
                consistency_warning = "adjacent_horizon_dropoff"
            elif len(accepted_horizons) == 1:
                consistency_warning = "single_horizon_fragility"
            elif rejected_horizons:
                consistency_warning = "mixed_horizon_outcomes"
        robust_across_horizons = (
            bool(accepted_horizons)
            and consistency_warning is None
            and len(accepted_horizons) >= required_robust_horizons
            and not rejected_horizons
        )
        if robust_across_horizons:
            robust_families.append(family)
        elif consistency_warning is not None:
            consistency_warning_families.append(family)
        family_consistency.append(
            ForecastScorecardFamilyConsistency(
                family=family,
                horizons_present=horizons_present,
                accepted_horizons=accepted_horizons,
                rejected_horizons=rejected_horizons,
                accepted_horizon_share=(len(accepted_horizons) / len(horizons_present) if horizons_present else 0.0),
                robust_across_horizons=robust_across_horizons,
                consistency_warning=consistency_warning,
                inconsistent_adjacent_pairs=inconsistent_adjacent_pairs,
            )
        )

    family_leaderboard: list[ForecastFamilyLeaderboardRow] = []
    for row in family_consistency:
        family_scorecards = sorted(grouped_scorecards.get(row.family, []), key=lambda item: item.horizon)
        horizon_count = len(family_scorecards)
        recent_support_horizon_share = (
            sum(1 for scorecard in family_scorecards if scorecard.recency.sufficient_recent_rows) / horizon_count
            if horizon_count
            else 0.0
        )
        future_journal_support_horizon_share = (
            sum(1 for scorecard in family_scorecards if scorecard.evidence.sufficient_future_journal_support) / horizon_count
            if horizon_count
            else 0.0
        )
        warning_reasons = tuple(
            sorted(
                {
                    str(reason)
                    for reason in [
                        row.consistency_warning,
                        *[scorecard.recency.staleness_warning for scorecard in family_scorecards],
                        *[scorecard.evidence.evidence_warning for scorecard in family_scorecards],
                    ]
                    if reason
                }
            )
        )
        leaderboard_tier = "robust" if row.robust_across_horizons else ("warning" if warning_reasons else "mixed")
        family_leaderboard.append(
            ForecastFamilyLeaderboardRow(
                family=row.family,
                leaderboard_tier=leaderboard_tier,
                robust_across_horizons=row.robust_across_horizons,
                accepted_horizon_share=row.accepted_horizon_share,
                recent_support_horizon_share=recent_support_horizon_share,
                future_journal_support_horizon_share=future_journal_support_horizon_share,
                warning_signal_count=len(warning_reasons),
                warning_reasons=warning_reasons,
                mean_brier_improvement=(
                    sum(
                        scorecard.evaluation.mean_baseline_brier - scorecard.evaluation.mean_hybrid_brier
                        for scorecard in family_scorecards
                    )
                    / horizon_count
                    if horizon_count
                    else 0.0
                ),
                mean_hybrid_net_pnl_bps=(
                    sum(scorecard.evaluation.mean_hybrid_net_pnl_bps for scorecard in family_scorecards) / horizon_count
                    if horizon_count
                    else 0.0
                ),
            )
        )

    family_leaderboard.sort(
        key=lambda row: (
            {"robust": 0, "mixed": 1, "warning": 2}.get(row.leaderboard_tier, 3),
            -row.accepted_horizon_share,
            -row.recent_support_horizon_share,
            -row.future_journal_support_horizon_share,
            -row.mean_brier_improvement,
            -row.mean_hybrid_net_pnl_bps,
            row.family,
        )
    )
    top_robust_families = tuple(row.family for row in family_leaderboard if row.leaderboard_tier == "robust")
    warning_rows = [row for row in family_leaderboard if row.leaderboard_tier == "warning"]
    warning_rows.sort(
        key=lambda row: (
            -row.warning_signal_count,
            row.accepted_horizon_share,
            row.recent_support_horizon_share,
            row.future_journal_support_horizon_share,
            row.mean_brier_improvement,
            row.mean_hybrid_net_pnl_bps,
            row.family,
        )
    )
    top_warning_prone_families = tuple(row.family for row in warning_rows)
    return (
        tuple(family_consistency),
        tuple(robust_families),
        tuple(consistency_warning_families),
        tuple(family_leaderboard),
        top_robust_families,
        top_warning_prone_families,
    )


def _select_recent_family_samples(
    grouped_samples: Mapping[tuple[str, int], Iterable[ForecastTrainingSample]],
    *,
    trend_recent_window_rows: int,
) -> tuple[ForecastTrainingSample, ...]:
    recent_samples: list[ForecastTrainingSample] = []
    for grouped_rows in grouped_samples.values():
        ordered_rows = sorted(grouped_rows, key=lambda sample: sample.timestamp)
        recent_samples.extend(ordered_rows[-max(1, int(trend_recent_window_rows)):])
    return tuple(recent_samples)


def _build_family_trends(
    *,
    full_family_consistency: Iterable[ForecastScorecardFamilyConsistency],
    full_family_leaderboard: Iterable[ForecastFamilyLeaderboardRow],
    recent_family_consistency: Iterable[ForecastScorecardFamilyConsistency],
    recent_family_leaderboard: Iterable[ForecastFamilyLeaderboardRow],
) -> tuple[tuple[ForecastFamilyTrendRow, ...], tuple[str, ...], tuple[str, ...]]:
    full_consistency_by_family = {row.family: row for row in full_family_consistency}
    full_leaderboard_by_family = {row.family: row for row in full_family_leaderboard}
    recent_consistency_by_family = {row.family: row for row in recent_family_consistency}
    recent_leaderboard_by_family = {row.family: row for row in recent_family_leaderboard}
    trend_rows: list[ForecastFamilyTrendRow] = []

    for family in sorted(full_leaderboard_by_family):
        full_row = full_leaderboard_by_family[family]
        full_consistency = full_consistency_by_family.get(family)
        full_horizon_count = len(full_consistency.horizons_present) if full_consistency is not None else 0
        recent_row = recent_leaderboard_by_family.get(family)
        recent_consistency = recent_consistency_by_family.get(family)
        recent_horizon_count = len(recent_consistency.horizons_present) if recent_consistency is not None else 0

        if recent_row is None or recent_consistency is None or recent_horizon_count < full_horizon_count:
            trend_rows.append(
                ForecastFamilyTrendRow(
                    family=family,
                    full_history_horizon_count=full_horizon_count,
                    recent_history_horizon_count=recent_horizon_count,
                    full_history_tier=full_row.leaderboard_tier,
                    recent_history_tier=None,
                    full_history_robust_across_horizons=full_row.robust_across_horizons,
                    recent_history_robust_across_horizons=None,
                    full_history_accepted_horizon_share=full_row.accepted_horizon_share,
                    recent_history_accepted_horizon_share=None,
                    accepted_horizon_share_delta=None,
                    full_history_warning_signal_count=full_row.warning_signal_count,
                    recent_history_warning_signal_count=None,
                    warning_signal_count_delta=None,
                    full_history_mean_brier_improvement=full_row.mean_brier_improvement,
                    recent_history_mean_brier_improvement=None,
                    mean_brier_improvement_delta=None,
                    full_history_mean_hybrid_net_pnl_bps=full_row.mean_hybrid_net_pnl_bps,
                    recent_history_mean_hybrid_net_pnl_bps=None,
                    mean_hybrid_net_pnl_bps_delta=None,
                    trend_label="insufficient_recent_window",
                )
            )
            continue

        accepted_horizon_share_delta = recent_row.accepted_horizon_share - full_row.accepted_horizon_share
        warning_signal_count_delta = recent_row.warning_signal_count - full_row.warning_signal_count
        mean_brier_improvement_delta = recent_row.mean_brier_improvement - full_row.mean_brier_improvement
        mean_hybrid_net_pnl_bps_delta = recent_row.mean_hybrid_net_pnl_bps - full_row.mean_hybrid_net_pnl_bps
        tier_delta = _tier_score(recent_row.leaderboard_tier) - _tier_score(full_row.leaderboard_tier)
        improving_signals = (
            int(accepted_horizon_share_delta > 0.0)
            + int(warning_signal_count_delta < 0)
            + int(mean_brier_improvement_delta > 0.0)
            + int(mean_hybrid_net_pnl_bps_delta > 0.0)
        )
        decaying_signals = (
            int(accepted_horizon_share_delta < 0.0)
            + int(warning_signal_count_delta > 0)
            + int(mean_brier_improvement_delta < 0.0)
            + int(mean_hybrid_net_pnl_bps_delta < 0.0)
        )
        if tier_delta > 0 or (tier_delta == 0 and improving_signals >= 2 and decaying_signals == 0):
            trend_label = "improving"
        elif tier_delta < 0 or (tier_delta == 0 and decaying_signals >= 2 and improving_signals == 0):
            trend_label = "decaying"
        else:
            trend_label = "stable"

        trend_rows.append(
            ForecastFamilyTrendRow(
                family=family,
                full_history_horizon_count=full_horizon_count,
                recent_history_horizon_count=recent_horizon_count,
                full_history_tier=full_row.leaderboard_tier,
                recent_history_tier=recent_row.leaderboard_tier,
                full_history_robust_across_horizons=full_row.robust_across_horizons,
                recent_history_robust_across_horizons=recent_row.robust_across_horizons,
                full_history_accepted_horizon_share=full_row.accepted_horizon_share,
                recent_history_accepted_horizon_share=recent_row.accepted_horizon_share,
                accepted_horizon_share_delta=accepted_horizon_share_delta,
                full_history_warning_signal_count=full_row.warning_signal_count,
                recent_history_warning_signal_count=recent_row.warning_signal_count,
                warning_signal_count_delta=warning_signal_count_delta,
                full_history_mean_brier_improvement=full_row.mean_brier_improvement,
                recent_history_mean_brier_improvement=recent_row.mean_brier_improvement,
                mean_brier_improvement_delta=mean_brier_improvement_delta,
                full_history_mean_hybrid_net_pnl_bps=full_row.mean_hybrid_net_pnl_bps,
                recent_history_mean_hybrid_net_pnl_bps=recent_row.mean_hybrid_net_pnl_bps,
                mean_hybrid_net_pnl_bps_delta=mean_hybrid_net_pnl_bps_delta,
                trend_label=trend_label,
            )
        )

    improving_rows = [row for row in trend_rows if row.trend_label == "improving"]
    improving_rows.sort(
        key=lambda row: (
            -(_tier_score(row.recent_history_tier) - _tier_score(row.full_history_tier)),
            -(row.accepted_horizon_share_delta or 0.0),
            row.warning_signal_count_delta or 0,
            -(row.mean_brier_improvement_delta or 0.0),
            -(row.mean_hybrid_net_pnl_bps_delta or 0.0),
            row.family,
        )
    )
    decaying_rows = [row for row in trend_rows if row.trend_label == "decaying"]
    decaying_rows.sort(
        key=lambda row: (
            _tier_score(row.recent_history_tier) - _tier_score(row.full_history_tier),
            row.accepted_horizon_share_delta or 0.0,
            -(row.warning_signal_count_delta or 0),
            row.mean_brier_improvement_delta or 0.0,
            row.mean_hybrid_net_pnl_bps_delta or 0.0,
            row.family,
        )
    )
    return (
        tuple(trend_rows),
        tuple(row.family for row in improving_rows),
        tuple(row.family for row in decaying_rows),
    )


def _family_market_ids(scorecards: Iterable[ForecastScorecard]) -> tuple[str, ...]:
    market_ids = sorted(
        {
            rollup.market_id
            for scorecard in scorecards
            for rollup in scorecard.market_rollups
            if rollup.market_id
        }
    )
    if market_ids:
        return tuple(market_ids)
    return tuple(
        sorted(
            {
                str(scorecard.dominant_market)
                for scorecard in scorecards
                if scorecard.dominant_market
            }
        )
    )


def _build_family_concentration_drift(
    *,
    full_scorecards: Iterable[ForecastScorecard],
    recent_scorecards: Iterable[ForecastScorecard],
) -> tuple[tuple[ForecastFamilyConcentrationDriftRow, ...], tuple[str, ...], tuple[str, ...]]:
    grouped_full: dict[str, list[ForecastScorecard]] = {}
    grouped_recent: dict[str, list[ForecastScorecard]] = {}
    for scorecard in full_scorecards:
        grouped_full.setdefault(scorecard.family, []).append(scorecard)
    for scorecard in recent_scorecards:
        grouped_recent.setdefault(scorecard.family, []).append(scorecard)

    drift_rows: list[ForecastFamilyConcentrationDriftRow] = []
    for family in sorted(grouped_full):
        ordered_full = sorted(grouped_full[family], key=lambda item: item.horizon)
        ordered_recent = sorted(grouped_recent.get(family, []), key=lambda item: item.horizon)
        full_horizon_count = len(ordered_full)
        recent_horizon_count = len(ordered_recent)
        full_market_ids = _family_market_ids(ordered_full)
        full_supported_market_count = len(full_market_ids)
        full_mean_dominant_market_share = (
            sum(scorecard.dominant_market_share for scorecard in ordered_full) / full_horizon_count
            if full_horizon_count
            else 0.0
        )
        full_dominance_warning_share = (
            sum(1 for scorecard in ordered_full if scorecard.dominance_warning is not None) / full_horizon_count
            if full_horizon_count
            else 0.0
        )

        if recent_horizon_count < full_horizon_count or not ordered_recent:
            drift_rows.append(
                ForecastFamilyConcentrationDriftRow(
                    family=family,
                    full_history_horizon_count=full_horizon_count,
                    recent_history_horizon_count=recent_horizon_count,
                    full_history_market_ids=full_market_ids,
                    recent_history_market_ids=(),
                    full_history_supported_market_count=full_supported_market_count,
                    recent_history_supported_market_count=None,
                    supported_market_count_delta=None,
                    full_history_mean_dominant_market_share=full_mean_dominant_market_share,
                    recent_history_mean_dominant_market_share=None,
                    dominant_market_share_delta=None,
                    full_history_dominance_warning_share=full_dominance_warning_share,
                    recent_history_dominance_warning_share=None,
                    dominance_warning_share_delta=None,
                    concentration_trend_label="insufficient_recent_window",
                )
            )
            continue

        recent_market_ids = _family_market_ids(ordered_recent)
        recent_supported_market_count = len(recent_market_ids)
        recent_mean_dominant_market_share = sum(
            scorecard.dominant_market_share for scorecard in ordered_recent
        ) / recent_horizon_count
        recent_dominance_warning_share = sum(
            1 for scorecard in ordered_recent if scorecard.dominance_warning is not None
        ) / recent_horizon_count
        supported_market_count_delta = recent_supported_market_count - full_supported_market_count
        dominant_market_share_delta = recent_mean_dominant_market_share - full_mean_dominant_market_share
        dominance_warning_share_delta = recent_dominance_warning_share - full_dominance_warning_share
        broadening_signals = (
            int(dominant_market_share_delta < 0.0)
            + int(dominance_warning_share_delta < 0.0)
            + int(supported_market_count_delta > 0)
        )
        narrowing_signals = (
            int(dominant_market_share_delta > 0.0)
            + int(dominance_warning_share_delta > 0.0)
            + int(supported_market_count_delta < 0)
        )
        if broadening_signals >= 2 and narrowing_signals == 0:
            concentration_trend_label = "broadening"
        elif narrowing_signals >= 2 and broadening_signals == 0:
            concentration_trend_label = "narrowing"
        else:
            concentration_trend_label = "stable"
        drift_rows.append(
            ForecastFamilyConcentrationDriftRow(
                family=family,
                full_history_horizon_count=full_horizon_count,
                recent_history_horizon_count=recent_horizon_count,
                full_history_market_ids=full_market_ids,
                recent_history_market_ids=recent_market_ids,
                full_history_supported_market_count=full_supported_market_count,
                recent_history_supported_market_count=recent_supported_market_count,
                supported_market_count_delta=supported_market_count_delta,
                full_history_mean_dominant_market_share=full_mean_dominant_market_share,
                recent_history_mean_dominant_market_share=recent_mean_dominant_market_share,
                dominant_market_share_delta=dominant_market_share_delta,
                full_history_dominance_warning_share=full_dominance_warning_share,
                recent_history_dominance_warning_share=recent_dominance_warning_share,
                dominance_warning_share_delta=dominance_warning_share_delta,
                concentration_trend_label=concentration_trend_label,
            )
        )

    broadening_rows = [row for row in drift_rows if row.concentration_trend_label == "broadening"]
    broadening_rows.sort(
        key=lambda row: (
            -(row.supported_market_count_delta or 0),
            row.dominant_market_share_delta or 0.0,
            row.dominance_warning_share_delta or 0.0,
            row.family,
        )
    )
    narrowing_rows = [row for row in drift_rows if row.concentration_trend_label == "narrowing"]
    narrowing_rows.sort(
        key=lambda row: (
            row.supported_market_count_delta or 0,
            -(row.dominant_market_share_delta or 0.0),
            -(row.dominance_warning_share_delta or 0.0),
            row.family,
        )
    )
    return (
        tuple(drift_rows),
        tuple(row.family for row in broadening_rows),
        tuple(row.family for row in narrowing_rows),
    )


def _dominant_market_ids(scorecards: Iterable[ForecastScorecard]) -> tuple[str, ...]:
    return tuple(
        sorted(
            {
                str(scorecard.dominant_market)
                for scorecard in scorecards
                if scorecard.dominant_market
            }
        )
    )


def _primary_dominant_market(scorecards: Iterable[ForecastScorecard]) -> str | None:
    dominant_counts: dict[str, int] = {}
    for scorecard in scorecards:
        if not scorecard.dominant_market:
            continue
        market_id = str(scorecard.dominant_market)
        dominant_counts[market_id] = dominant_counts.get(market_id, 0) + 1
    if not dominant_counts:
        return None
    return max(dominant_counts.items(), key=lambda item: (item[1], item[0]))[0]


def _build_family_dominant_market_churn(
    *,
    full_scorecards: Iterable[ForecastScorecard],
    recent_scorecards: Iterable[ForecastScorecard],
) -> tuple[tuple[ForecastFamilyDominantMarketChurnRow, ...], tuple[str, ...], tuple[str, ...]]:
    grouped_full: dict[str, list[ForecastScorecard]] = {}
    grouped_recent: dict[str, list[ForecastScorecard]] = {}
    for scorecard in full_scorecards:
        grouped_full.setdefault(scorecard.family, []).append(scorecard)
    for scorecard in recent_scorecards:
        grouped_recent.setdefault(scorecard.family, []).append(scorecard)

    churn_rows: list[ForecastFamilyDominantMarketChurnRow] = []
    for family in sorted(grouped_full):
        ordered_full = sorted(grouped_full[family], key=lambda item: item.horizon)
        ordered_recent = sorted(grouped_recent.get(family, []), key=lambda item: item.horizon)
        full_horizon_count = len(ordered_full)
        recent_horizon_count = len(ordered_recent)
        full_dominant_market_ids = _dominant_market_ids(ordered_full)
        full_primary_dominant_market = _primary_dominant_market(ordered_full)

        if recent_horizon_count < full_horizon_count or not ordered_recent:
            churn_rows.append(
                ForecastFamilyDominantMarketChurnRow(
                    family=family,
                    full_history_horizon_count=full_horizon_count,
                    recent_history_horizon_count=recent_horizon_count,
                    full_history_dominant_market_ids=full_dominant_market_ids,
                    recent_history_dominant_market_ids=(),
                    full_history_primary_dominant_market=full_primary_dominant_market,
                    recent_history_primary_dominant_market=None,
                    stable_core_market_ids=(),
                    dominant_market_overlap_count=None,
                    dominant_market_turnover_count=None,
                    dominant_market_overlap_share=None,
                    primary_dominant_market_changed=None,
                    dominant_market_churn_label="insufficient_recent_window",
                )
            )
            continue

        recent_dominant_market_ids = _dominant_market_ids(ordered_recent)
        recent_primary_dominant_market = _primary_dominant_market(ordered_recent)
        stable_core_market_ids = tuple(sorted(set(full_dominant_market_ids) & set(recent_dominant_market_ids)))
        dominant_market_overlap_count = len(stable_core_market_ids)
        dominant_market_turnover_count = len(set(full_dominant_market_ids) ^ set(recent_dominant_market_ids))
        union_count = len(set(full_dominant_market_ids) | set(recent_dominant_market_ids))
        dominant_market_overlap_share = dominant_market_overlap_count / union_count if union_count else 0.0
        primary_dominant_market_changed = recent_primary_dominant_market != full_primary_dominant_market
        dominant_market_churn_label = (
            "rotating"
            if primary_dominant_market_changed or dominant_market_turnover_count > 0
            else "stable_core"
        )
        churn_rows.append(
            ForecastFamilyDominantMarketChurnRow(
                family=family,
                full_history_horizon_count=full_horizon_count,
                recent_history_horizon_count=recent_horizon_count,
                full_history_dominant_market_ids=full_dominant_market_ids,
                recent_history_dominant_market_ids=recent_dominant_market_ids,
                full_history_primary_dominant_market=full_primary_dominant_market,
                recent_history_primary_dominant_market=recent_primary_dominant_market,
                stable_core_market_ids=stable_core_market_ids,
                dominant_market_overlap_count=dominant_market_overlap_count,
                dominant_market_turnover_count=dominant_market_turnover_count,
                dominant_market_overlap_share=dominant_market_overlap_share,
                primary_dominant_market_changed=primary_dominant_market_changed,
                dominant_market_churn_label=dominant_market_churn_label,
            )
        )

    rotating_rows = [row for row in churn_rows if row.dominant_market_churn_label == "rotating"]
    rotating_rows.sort(
        key=lambda row: (
            -(1 if row.primary_dominant_market_changed else 0),
            -(row.dominant_market_turnover_count or 0),
            row.dominant_market_overlap_share if row.dominant_market_overlap_share is not None else 1.0,
            row.family,
        )
    )
    stable_core_rows = [row for row in churn_rows if row.dominant_market_churn_label == "stable_core"]
    stable_core_rows.sort(
        key=lambda row: (
            -(row.dominant_market_overlap_share or 0.0),
            row.dominant_market_turnover_count or 0,
            row.family,
        )
    )
    return (
        tuple(churn_rows),
        tuple(row.family for row in rotating_rows),
        tuple(row.family for row in stable_core_rows),
    )


def _build_family_support_core_overlap(
    *,
    full_scorecards: Iterable[ForecastScorecard],
    recent_scorecards: Iterable[ForecastScorecard],
) -> tuple[tuple[ForecastFamilySupportCoreOverlapRow, ...], tuple[str, ...], tuple[str, ...]]:
    grouped_full: dict[str, list[ForecastScorecard]] = {}
    grouped_recent: dict[str, list[ForecastScorecard]] = {}
    for scorecard in full_scorecards:
        grouped_full.setdefault(scorecard.family, []).append(scorecard)
    for scorecard in recent_scorecards:
        grouped_recent.setdefault(scorecard.family, []).append(scorecard)

    overlap_rows: list[ForecastFamilySupportCoreOverlapRow] = []
    for family in sorted(grouped_full):
        ordered_full = sorted(grouped_full[family], key=lambda item: item.horizon)
        ordered_recent = sorted(grouped_recent.get(family, []), key=lambda item: item.horizon)
        full_horizon_count = len(ordered_full)
        recent_horizon_count = len(ordered_recent)
        full_support_market_ids = _family_market_ids(ordered_full)
        full_primary_dominant_market = _primary_dominant_market(ordered_full)

        if recent_horizon_count < full_horizon_count or not ordered_recent:
            overlap_rows.append(
                ForecastFamilySupportCoreOverlapRow(
                    family=family,
                    full_history_horizon_count=full_horizon_count,
                    recent_history_horizon_count=recent_horizon_count,
                    full_history_support_market_ids=full_support_market_ids,
                    recent_history_support_market_ids=(),
                    stable_support_core_market_ids=(),
                    support_market_overlap_count=None,
                    support_market_turnover_count=None,
                    support_market_overlap_share=None,
                    dominant_market_changed_with_stable_support_core=None,
                    support_core_overlap_label="insufficient_recent_window",
                )
            )
            continue

        recent_support_market_ids = _family_market_ids(ordered_recent)
        recent_primary_dominant_market = _primary_dominant_market(ordered_recent)
        stable_support_core_market_ids = tuple(sorted(set(full_support_market_ids) & set(recent_support_market_ids)))
        support_market_overlap_count = len(stable_support_core_market_ids)
        support_market_turnover_count = len(set(full_support_market_ids) ^ set(recent_support_market_ids))
        support_union_count = len(set(full_support_market_ids) | set(recent_support_market_ids))
        support_market_overlap_share = support_market_overlap_count / support_union_count if support_union_count else 0.0
        support_core_overlap_label = (
            "stable_support_core"
            if support_market_turnover_count == 0 and support_market_overlap_share == 1.0
            else "support_rotation"
        )
        dominant_market_changed_with_stable_support_core = (
            support_core_overlap_label == "stable_support_core"
            and recent_primary_dominant_market != full_primary_dominant_market
        )
        overlap_rows.append(
            ForecastFamilySupportCoreOverlapRow(
                family=family,
                full_history_horizon_count=full_horizon_count,
                recent_history_horizon_count=recent_horizon_count,
                full_history_support_market_ids=full_support_market_ids,
                recent_history_support_market_ids=recent_support_market_ids,
                stable_support_core_market_ids=stable_support_core_market_ids,
                support_market_overlap_count=support_market_overlap_count,
                support_market_turnover_count=support_market_turnover_count,
                support_market_overlap_share=support_market_overlap_share,
                dominant_market_changed_with_stable_support_core=dominant_market_changed_with_stable_support_core,
                support_core_overlap_label=support_core_overlap_label,
            )
        )

    support_rotation_rows = [row for row in overlap_rows if row.support_core_overlap_label == "support_rotation"]
    support_rotation_rows.sort(
        key=lambda row: (
            -(row.support_market_turnover_count or 0),
            row.support_market_overlap_share if row.support_market_overlap_share is not None else 1.0,
            row.family,
        )
    )
    stable_support_rows = [row for row in overlap_rows if row.support_core_overlap_label == "stable_support_core"]
    stable_support_rows.sort(
        key=lambda row: (
            -(1 if row.dominant_market_changed_with_stable_support_core else 0),
            -(row.support_market_overlap_share or 0.0),
            row.family,
        )
    )
    return (
        tuple(overlap_rows),
        tuple(row.family for row in support_rotation_rows),
        tuple(row.family for row in stable_support_rows),
    )


def _build_family_support_basket_stability(
    *,
    support_core_rows: Iterable[ForecastFamilySupportCoreOverlapRow],
    concentration_rows: Iterable[ForecastFamilyConcentrationDriftRow],
) -> tuple[tuple[ForecastFamilySupportBasketStabilityRow, ...], tuple[str, ...], tuple[str, ...]]:
    concentration_by_family = {row.family: row for row in concentration_rows}
    stability_rows: list[ForecastFamilySupportBasketStabilityRow] = []
    for support_row in support_core_rows:
        concentration_row = concentration_by_family.get(support_row.family)
        if concentration_row is None:
            continue
        label = "insufficient_recent_window"
        if support_row.support_core_overlap_label == "stable_support_core":
            dominant_share_delta = concentration_row.dominant_market_share_delta
            warning_share_delta = concentration_row.dominance_warning_share_delta
            if (
                support_row.dominant_market_changed_with_stable_support_core
                or abs(dominant_share_delta or 0.0) >= 0.2
                or abs(warning_share_delta or 0.0) >= 0.5
            ):
                label = "support_weight_rotation"
            else:
                label = "stable_support_balance"
        elif support_row.support_core_overlap_label == "support_rotation":
            label = "support_rotation"
        stability_rows.append(
            ForecastFamilySupportBasketStabilityRow(
                family=support_row.family,
                full_history_horizon_count=support_row.full_history_horizon_count,
                recent_history_horizon_count=support_row.recent_history_horizon_count,
                full_history_support_market_ids=support_row.full_history_support_market_ids,
                recent_history_support_market_ids=support_row.recent_history_support_market_ids,
                stable_support_core_market_ids=support_row.stable_support_core_market_ids,
                full_history_mean_dominant_market_share=concentration_row.full_history_mean_dominant_market_share,
                recent_history_mean_dominant_market_share=concentration_row.recent_history_mean_dominant_market_share,
                dominant_market_share_delta=concentration_row.dominant_market_share_delta,
                full_history_dominance_warning_share=concentration_row.full_history_dominance_warning_share,
                recent_history_dominance_warning_share=concentration_row.recent_history_dominance_warning_share,
                dominance_warning_share_delta=concentration_row.dominance_warning_share_delta,
                dominant_market_changed_with_stable_support_core=support_row.dominant_market_changed_with_stable_support_core,
                support_basket_stability_label=label,
            )
        )

    weight_rotation_rows = [row for row in stability_rows if row.support_basket_stability_label == "support_weight_rotation"]
    weight_rotation_rows.sort(
        key=lambda row: (
            -(1 if row.dominant_market_changed_with_stable_support_core else 0),
            -(abs(row.dominant_market_share_delta or 0.0)),
            -(abs(row.dominance_warning_share_delta or 0.0)),
            row.family,
        )
    )
    stable_balance_rows = [row for row in stability_rows if row.support_basket_stability_label == "stable_support_balance"]
    stable_balance_rows.sort(
        key=lambda row: (
            abs(row.dominant_market_share_delta or 0.0),
            abs(row.dominance_warning_share_delta or 0.0),
            row.family,
        )
    )
    return (
        tuple(stability_rows),
        tuple(row.family for row in weight_rotation_rows),
        tuple(row.family for row in stable_balance_rows),
    )


def _build_family_support_basket_balance_leaderboard(
    stability_rows: Iterable[ForecastFamilySupportBasketStabilityRow],
) -> tuple[
    tuple[ForecastFamilySupportBasketBalanceLeaderboardRow, ...],
    tuple[str, ...],
    tuple[str, ...],
]:
    def _instability_score(row: ForecastFamilySupportBasketStabilityRow) -> float | None:
        if row.support_basket_stability_label == "insufficient_recent_window":
            return None
        base_score = {
            "stable_support_balance": 0.0,
            "support_weight_rotation": 0.0,
            "support_rotation": 2.0,
        }.get(row.support_basket_stability_label, 3.0)
        return (
            base_score
            + abs(row.dominant_market_share_delta or 0.0)
            + abs(row.dominance_warning_share_delta or 0.0)
            + (0.5 if row.dominant_market_changed_with_stable_support_core else 0.0)
        )

    def _leaderboard_tier(
        row: ForecastFamilySupportBasketStabilityRow,
        score: float | None,
    ) -> str:
        if row.support_basket_stability_label == "insufficient_recent_window":
            return "insufficient_recent_window"
        if row.support_basket_stability_label == "stable_support_balance":
            return "stable_balance_leader" if (score or 0.0) <= 0.1 else "stable_balance_watch"
        if row.support_basket_stability_label == "support_weight_rotation":
            return "weight_rotation_watch" if (score or 0.0) < 2.0 else "weight_rotation_warning"
        return "support_rotation_warning"

    scored_rows: list[tuple[float | None, ForecastFamilySupportBasketStabilityRow]] = [
        (_instability_score(row), row) for row in stability_rows
    ]
    scored_rows.sort(
        key=lambda item: (
            item[0] is None,
            item[0] if item[0] is not None else float("inf"),
            item[1].family,
        )
    )

    leaderboard_rows: list[ForecastFamilySupportBasketBalanceLeaderboardRow] = []
    for index, (score, row) in enumerate(scored_rows, start=1):
        leaderboard_rows.append(
            ForecastFamilySupportBasketBalanceLeaderboardRow(
                family=row.family,
                support_basket_stability_label=row.support_basket_stability_label,
                stable_support_core_size=len(row.stable_support_core_market_ids),
                dominant_market_changed_with_stable_support_core=row.dominant_market_changed_with_stable_support_core,
                dominant_market_share_delta=row.dominant_market_share_delta,
                dominance_warning_share_delta=row.dominance_warning_share_delta,
                balance_instability_score=score,
                balance_leaderboard_tier=_leaderboard_tier(row, score),
                balance_leaderboard_rank=index,
            )
        )

    stable_balance_leaders = [
        row for row in leaderboard_rows if row.support_basket_stability_label == "stable_support_balance"
    ]
    stable_balance_leaders.sort(
        key=lambda row: (
            row.balance_instability_score if row.balance_instability_score is not None else float("inf"),
            row.family,
        )
    )
    weight_rotation_leaders = [
        row for row in leaderboard_rows if row.support_basket_stability_label == "support_weight_rotation"
    ]
    weight_rotation_leaders.sort(
        key=lambda row: (
            -(row.balance_instability_score or 0.0),
            row.family,
        )
    )
    return (
        tuple(leaderboard_rows),
        tuple(row.family for row in weight_rotation_leaders),
        tuple(row.family for row in stable_balance_leaders),
    )


def _build_family_support_basket_balance_contributors(
    leaderboard_rows: Iterable[ForecastFamilySupportBasketBalanceLeaderboardRow],
) -> tuple[
    tuple[ForecastFamilySupportBasketBalanceContributorRow, ...],
    tuple[str, ...],
    tuple[str, ...],
]:
    contributor_rows: list[ForecastFamilySupportBasketBalanceContributorRow] = []
    for row in leaderboard_rows:
        if row.balance_instability_score is None:
            contributor_rows.append(
                ForecastFamilySupportBasketBalanceContributorRow(
                    family=row.family,
                    support_basket_stability_label=row.support_basket_stability_label,
                    balance_leaderboard_tier=row.balance_leaderboard_tier,
                    balance_leaderboard_rank=row.balance_leaderboard_rank,
                    balance_instability_score=None,
                    support_rotation_instability_component=None,
                    dominant_share_instability_component=None,
                    dominance_warning_instability_component=None,
                    dominant_market_switch_instability_component=None,
                    balance_contributor_label="insufficient_recent_window",
                )
            )
            continue

        support_rotation_component = 2.0 if row.support_basket_stability_label == "support_rotation" else 0.0
        dominant_share_component = abs(row.dominant_market_share_delta or 0.0)
        dominance_warning_component = abs(row.dominance_warning_share_delta or 0.0)
        dominant_market_switch_component = 0.5 if row.dominant_market_changed_with_stable_support_core else 0.0
        component_scores = {
            "support_rotation_driver": support_rotation_component,
            "dominant_share_drift_driver": dominant_share_component,
            "dominance_warning_drift_driver": dominance_warning_component,
            "dominant_market_switch_driver": dominant_market_switch_component,
        }
        strongest_component = max(component_scores.values())
        if strongest_component <= 0.0:
            contributor_label = "stable_balance"
        else:
            strongest_labels = [
                label for label, value in component_scores.items() if abs(value - strongest_component) <= 1e-9 and value > 0.0
            ]
            contributor_label = strongest_labels[0] if len(strongest_labels) == 1 else "mixed_balance_drift"

        contributor_rows.append(
            ForecastFamilySupportBasketBalanceContributorRow(
                family=row.family,
                support_basket_stability_label=row.support_basket_stability_label,
                balance_leaderboard_tier=row.balance_leaderboard_tier,
                balance_leaderboard_rank=row.balance_leaderboard_rank,
                balance_instability_score=row.balance_instability_score,
                support_rotation_instability_component=support_rotation_component,
                dominant_share_instability_component=dominant_share_component,
                dominance_warning_instability_component=dominance_warning_component,
                dominant_market_switch_instability_component=dominant_market_switch_component,
                balance_contributor_label=contributor_label,
            )
        )

    dominant_share_rows = [
        row for row in contributor_rows if (row.dominant_share_instability_component or 0.0) > 0.0
    ]
    dominant_share_rows.sort(
        key=lambda row: (
            -(row.dominant_share_instability_component or 0.0),
            -(row.balance_instability_score or 0.0),
            row.balance_leaderboard_rank,
            row.family,
        )
    )
    warning_rows = [
        row for row in contributor_rows if (row.dominance_warning_instability_component or 0.0) > 0.0
    ]
    warning_rows.sort(
        key=lambda row: (
            -(row.dominance_warning_instability_component or 0.0),
            -(row.balance_instability_score or 0.0),
            row.balance_leaderboard_rank,
            row.family,
        )
    )
    return (
        tuple(contributor_rows),
        tuple(row.family for row in dominant_share_rows),
        tuple(row.family for row in warning_rows),
    )


def _build_family_support_basket_driver_concentration(
    contributor_rows: Iterable[ForecastFamilySupportBasketBalanceContributorRow],
) -> tuple[
    tuple[ForecastFamilySupportBasketDriverConcentrationRow, ...],
    tuple[str, ...],
    tuple[str, ...],
]:
    concentration_rows: list[ForecastFamilySupportBasketDriverConcentrationRow] = []
    for row in contributor_rows:
        if row.balance_instability_score is None:
            concentration_rows.append(
                ForecastFamilySupportBasketDriverConcentrationRow(
                    family=row.family,
                    balance_contributor_label=row.balance_contributor_label,
                    balance_leaderboard_tier=row.balance_leaderboard_tier,
                    balance_leaderboard_rank=row.balance_leaderboard_rank,
                    balance_instability_score=None,
                    active_instability_driver_count=None,
                    primary_instability_driver=None,
                    primary_instability_driver_score=None,
                    primary_instability_driver_share=None,
                    secondary_instability_driver=None,
                    secondary_instability_driver_score=None,
                    driver_concentration_gap=None,
                    driver_concentration_label="insufficient_recent_window",
                )
            )
            continue

        component_scores = [
            ("support_rotation", row.support_rotation_instability_component or 0.0),
            ("dominant_share", row.dominant_share_instability_component or 0.0),
            ("dominance_warning", row.dominance_warning_instability_component or 0.0),
            ("dominant_market_switch", row.dominant_market_switch_instability_component or 0.0),
        ]
        positive_components = [item for item in component_scores if item[1] > 0.0]
        if not positive_components:
            concentration_rows.append(
                ForecastFamilySupportBasketDriverConcentrationRow(
                    family=row.family,
                    balance_contributor_label=row.balance_contributor_label,
                    balance_leaderboard_tier=row.balance_leaderboard_tier,
                    balance_leaderboard_rank=row.balance_leaderboard_rank,
                    balance_instability_score=row.balance_instability_score,
                    active_instability_driver_count=0,
                    primary_instability_driver=None,
                    primary_instability_driver_score=None,
                    primary_instability_driver_share=None,
                    secondary_instability_driver=None,
                    secondary_instability_driver_score=None,
                    driver_concentration_gap=None,
                    driver_concentration_label="stable_balance",
                )
            )
            continue

        positive_components.sort(key=lambda item: (-item[1], item[0]))
        primary_driver, primary_score = positive_components[0]
        secondary_driver = None
        secondary_score = None
        if len(positive_components) > 1:
            secondary_driver, secondary_score = positive_components[1]
        total_score = sum(value for _, value in positive_components)
        primary_share = primary_score / total_score if total_score > 0.0 else None
        concentration_gap = None if secondary_score is None else primary_score - secondary_score
        if len(positive_components) == 1:
            concentration_label = "single_driver_concentration"
        elif (primary_share or 0.0) >= 0.75:
            concentration_label = "concentrated_driver"
        else:
            concentration_label = "mixed_driver_blend"

        concentration_rows.append(
            ForecastFamilySupportBasketDriverConcentrationRow(
                family=row.family,
                balance_contributor_label=row.balance_contributor_label,
                balance_leaderboard_tier=row.balance_leaderboard_tier,
                balance_leaderboard_rank=row.balance_leaderboard_rank,
                balance_instability_score=row.balance_instability_score,
                active_instability_driver_count=len(positive_components),
                primary_instability_driver=primary_driver,
                primary_instability_driver_score=primary_score,
                primary_instability_driver_share=primary_share,
                secondary_instability_driver=secondary_driver,
                secondary_instability_driver_score=secondary_score,
                driver_concentration_gap=concentration_gap,
                driver_concentration_label=concentration_label,
            )
        )

    mixed_rows = [
        row for row in concentration_rows if row.driver_concentration_label == "mixed_driver_blend"
    ]
    mixed_rows.sort(
        key=lambda row: (
            row.primary_instability_driver_share if row.primary_instability_driver_share is not None else 1.0,
            -(row.balance_instability_score or 0.0),
            row.balance_leaderboard_rank,
            row.family,
        )
    )
    concentrated_rows = [
        row for row in concentration_rows
        if row.driver_concentration_label in {"single_driver_concentration", "concentrated_driver"}
    ]
    concentrated_rows.sort(
        key=lambda row: (
            -(row.primary_instability_driver_share or 0.0),
            -(row.balance_instability_score or 0.0),
            row.balance_leaderboard_rank,
            row.family,
        )
    )
    return (
        tuple(concentration_rows),
        tuple(row.family for row in mixed_rows),
        tuple(row.family for row in concentrated_rows),
    )


def _build_family_support_basket_driver_persistence(
    concentration_rows: Iterable[ForecastFamilySupportBasketDriverConcentrationRow],
) -> tuple[
    tuple[ForecastFamilySupportBasketDriverPersistenceRow, ...],
    tuple[str, ...],
    tuple[str, ...],
]:
    persistence_rows: list[ForecastFamilySupportBasketDriverPersistenceRow] = []
    for row in concentration_rows:
        if row.driver_concentration_label == "insufficient_recent_window":
            persistence_label = "insufficient_recent_window"
        elif row.driver_concentration_label == "stable_balance":
            persistence_label = "persistent_stable_balance"
        elif row.driver_concentration_label in {"single_driver_concentration", "concentrated_driver"}:
            persistence_label = "persistent_driver"
        else:
            persistence_label = "driver_switching"

        persistence_rows.append(
            ForecastFamilySupportBasketDriverPersistenceRow(
                family=row.family,
                balance_contributor_label=row.balance_contributor_label,
                driver_concentration_label=row.driver_concentration_label,
                balance_leaderboard_tier=row.balance_leaderboard_tier,
                balance_leaderboard_rank=row.balance_leaderboard_rank,
                balance_instability_score=row.balance_instability_score,
                active_instability_driver_count=row.active_instability_driver_count,
                primary_instability_driver=row.primary_instability_driver,
                primary_instability_driver_score=row.primary_instability_driver_score,
                primary_instability_driver_share=row.primary_instability_driver_share,
                secondary_instability_driver=row.secondary_instability_driver,
                secondary_instability_driver_score=row.secondary_instability_driver_score,
                driver_concentration_gap=row.driver_concentration_gap,
                driver_persistence_label=persistence_label,
            )
        )

    persistent_rows = [row for row in persistence_rows if row.driver_persistence_label == "persistent_driver"]
    persistent_rows.sort(
        key=lambda row: (
            -(row.primary_instability_driver_share or 0.0),
            -(row.balance_instability_score or 0.0),
            row.balance_leaderboard_rank,
            row.family,
        )
    )
    switching_rows = [row for row in persistence_rows if row.driver_persistence_label == "driver_switching"]
    switching_rows.sort(
        key=lambda row: (
            row.primary_instability_driver_share if row.primary_instability_driver_share is not None else 1.0,
            -(row.balance_instability_score or 0.0),
            row.balance_leaderboard_rank,
            row.family,
        )
    )
    return (
        tuple(persistence_rows),
        tuple(row.family for row in persistent_rows),
        tuple(row.family for row in switching_rows),
    )


def _build_family_support_basket_driver_switch_severity(
    persistence_rows: Iterable[ForecastFamilySupportBasketDriverPersistenceRow],
) -> tuple[
    tuple[ForecastFamilySupportBasketDriverSwitchSeverityRow, ...],
    tuple[str, ...],
    tuple[str, ...],
]:
    severity_rows: list[ForecastFamilySupportBasketDriverSwitchSeverityRow] = []
    for row in persistence_rows:
        if row.driver_persistence_label == "insufficient_recent_window":
            switching_pressure = None
            severity_score = None
            severity_label = "insufficient_recent_window"
        elif row.driver_persistence_label != "driver_switching":
            switching_pressure = None
            severity_score = None
            severity_label = "no_driver_switching"
        else:
            switching_pressure = 1.0 - float(row.primary_instability_driver_share or 0.0)
            severity_score = (row.balance_instability_score or 0.0) * switching_pressure
            severity_label = "severe_driver_switching" if severity_score >= 1.0 else "mild_driver_switching"

        severity_rows.append(
            ForecastFamilySupportBasketDriverSwitchSeverityRow(
                family=row.family,
                driver_persistence_label=row.driver_persistence_label,
                balance_contributor_label=row.balance_contributor_label,
                driver_concentration_label=row.driver_concentration_label,
                balance_leaderboard_tier=row.balance_leaderboard_tier,
                balance_leaderboard_rank=row.balance_leaderboard_rank,
                balance_instability_score=row.balance_instability_score,
                active_instability_driver_count=row.active_instability_driver_count,
                primary_instability_driver=row.primary_instability_driver,
                primary_instability_driver_share=row.primary_instability_driver_share,
                secondary_instability_driver=row.secondary_instability_driver,
                driver_concentration_gap=row.driver_concentration_gap,
                driver_switching_pressure=switching_pressure,
                switch_severity_score=severity_score,
                switch_severity_label=severity_label,
            )
        )

    severe_rows = [row for row in severity_rows if row.switch_severity_label == "severe_driver_switching"]
    severe_rows.sort(
        key=lambda row: (
            -(row.switch_severity_score or 0.0),
            row.balance_leaderboard_rank,
            row.family,
        )
    )
    mild_rows = [row for row in severity_rows if row.switch_severity_label == "mild_driver_switching"]
    mild_rows.sort(
        key=lambda row: (
            -(row.switch_severity_score or 0.0),
            row.balance_leaderboard_rank,
            row.family,
        )
    )
    return (
        tuple(severity_rows),
        tuple(row.family for row in severe_rows),
        tuple(row.family for row in mild_rows),
    )


def _build_family_support_basket_driver_handoff(
    severity_rows: Iterable[ForecastFamilySupportBasketDriverSwitchSeverityRow],
) -> tuple[
    tuple[ForecastFamilySupportBasketDriverHandoffRow, ...],
    tuple[str, ...],
    tuple[str, ...],
]:
    handoff_rows: list[ForecastFamilySupportBasketDriverHandoffRow] = []
    clear_rows: list[tuple[ForecastFamilySupportBasketDriverHandoffRow, float, float]] = []
    ambiguous_rows: list[tuple[ForecastFamilySupportBasketDriverHandoffRow, float, float]] = []

    for row in severity_rows:
        secondary_share = None
        top_two_share = None
        handoff = None
        if row.switch_severity_label == "insufficient_recent_window":
            handoff_label = "insufficient_recent_window"
        elif row.switch_severity_label == "no_driver_switching":
            handoff_label = "no_driver_switching"
        else:
            total_score = float(row.balance_instability_score or 0.0)
            primary_share = float(row.primary_instability_driver_share or 0.0)
            primary_score = primary_share * total_score
            if row.secondary_instability_driver is not None and total_score > 0.0 and row.driver_concentration_gap is not None:
                secondary_score = max(primary_score - float(row.driver_concentration_gap), 0.0)
                secondary_share = min(max(secondary_score / total_score, 0.0), 1.0)
                top_two_share = min(primary_share + secondary_share, 1.0)
                if row.primary_instability_driver is not None:
                    handoff = f"{row.primary_instability_driver}->{row.secondary_instability_driver}"
            active_driver_count = row.active_instability_driver_count or 0
            is_clear_two_driver_handoff = (
                row.primary_instability_driver is not None
                and row.secondary_instability_driver is not None
                and secondary_share is not None
                and top_two_share is not None
                and active_driver_count <= 3
                and top_two_share >= 0.8
            )
            handoff_label = "clear_two_driver_handoff" if is_clear_two_driver_handoff else "ambiguous_multi_driver_switching"

        handoff_row = ForecastFamilySupportBasketDriverHandoffRow(
            family=row.family,
            switch_severity_label=row.switch_severity_label,
            driver_persistence_label=row.driver_persistence_label,
            balance_contributor_label=row.balance_contributor_label,
            driver_concentration_label=row.driver_concentration_label,
            balance_leaderboard_tier=row.balance_leaderboard_tier,
            balance_leaderboard_rank=row.balance_leaderboard_rank,
            active_instability_driver_count=row.active_instability_driver_count,
            primary_instability_driver=row.primary_instability_driver,
            primary_instability_driver_share=row.primary_instability_driver_share,
            secondary_instability_driver=row.secondary_instability_driver,
            secondary_instability_driver_share=secondary_share,
            switch_severity_score=row.switch_severity_score,
            top_two_instability_driver_share=top_two_share,
            driver_handoff=handoff,
            driver_handoff_label=handoff_label,
        )
        handoff_rows.append(handoff_row)

        severity_score = row.switch_severity_score or 0.0
        handoff_share = top_two_share or 0.0
        if handoff_label == "clear_two_driver_handoff":
            clear_rows.append((handoff_row, severity_score, handoff_share))
        elif handoff_label == "ambiguous_multi_driver_switching":
            ambiguous_rows.append((handoff_row, severity_score, handoff_share))

    clear_rows.sort(
        key=lambda item: (
            -item[1],
            -item[2],
            item[0].balance_leaderboard_rank,
            item[0].family,
        )
    )
    ambiguous_rows.sort(
        key=lambda item: (
            -item[1],
            item[2],
            item[0].balance_leaderboard_rank,
            item[0].family,
        )
    )
    return (
        tuple(handoff_rows),
        tuple(row.family for row, _, _ in clear_rows),
        tuple(row.family for row, _, _ in ambiguous_rows),
    )


def _build_family_support_basket_driver_handoff_pair_leaderboard(
    handoff_rows: Iterable[ForecastFamilySupportBasketDriverHandoffRow],
) -> tuple[
    tuple[ForecastFamilySupportBasketDriverHandoffPairLeaderboardRow, ...],
    tuple[str, ...],
    tuple[str, ...],
    tuple[str, ...],
    tuple[str, ...],
]:
    grouped_rows: dict[str, list[ForecastFamilySupportBasketDriverHandoffRow]] = {}
    for row in handoff_rows:
        if row.driver_handoff is None:
            continue
        grouped_rows.setdefault(row.driver_handoff, []).append(row)

    leaderboard_rows: list[ForecastFamilySupportBasketDriverHandoffPairLeaderboardRow] = []
    for driver_handoff, rows in grouped_rows.items():
        ordered_rows = sorted(rows, key=lambda item: item.family)
        families = tuple(row.family for row in ordered_rows)
        family_count = len(ordered_rows)
        clear_count = sum(1 for row in ordered_rows if row.driver_handoff_label == "clear_two_driver_handoff")
        ambiguous_count = sum(1 for row in ordered_rows if row.driver_handoff_label == "ambiguous_multi_driver_switching")
        severe_count = sum(1 for row in ordered_rows if row.switch_severity_label == "severe_driver_switching")
        mild_count = sum(1 for row in ordered_rows if row.switch_severity_label == "mild_driver_switching")
        severe_share = severe_count / family_count
        mild_share = mild_count / family_count
        mean_switch_severity_score = sum(float(row.switch_severity_score or 0.0) for row in ordered_rows) / family_count
        mean_top_two_share = sum(float(row.top_two_instability_driver_share or 0.0) for row in ordered_rows) / family_count
        if clear_count > ambiguous_count:
            pair_label = "recurring_clear_handoff"
        elif ambiguous_count > clear_count:
            pair_label = "recurring_ambiguous_switch_cluster"
        else:
            pair_label = "mixed_clear_ambiguous_cluster"
        if severe_count > mild_count:
            severity_mix_label = "severe_switch_dominant"
        elif mild_count > severe_count:
            severity_mix_label = "mild_switch_dominant"
        else:
            severity_mix_label = "balanced_switch_mix"
        leaderboard_rows.append(
            ForecastFamilySupportBasketDriverHandoffPairLeaderboardRow(
                driver_handoff=driver_handoff,
                families=families,
                handoff_pair_rank=0,
                family_count=family_count,
                clear_handoff_family_count=clear_count,
                ambiguous_switch_family_count=ambiguous_count,
                severe_switch_family_count=severe_count,
                mild_switch_family_count=mild_count,
                severe_switch_share=severe_share,
                mild_switch_share=mild_share,
                mean_switch_severity_score=mean_switch_severity_score,
                mean_top_two_instability_driver_share=mean_top_two_share,
                handoff_pair_label=pair_label,
                switch_severity_mix_label=severity_mix_label,
            )
        )

    leaderboard_rows.sort(
        key=lambda row: (
            -row.family_count,
            -max(row.clear_handoff_family_count, row.ambiguous_switch_family_count),
            -row.mean_switch_severity_score,
            -row.mean_top_two_instability_driver_share,
            row.driver_handoff,
        )
    )
    ranked_rows = tuple(
        ForecastFamilySupportBasketDriverHandoffPairLeaderboardRow(
            driver_handoff=row.driver_handoff,
            families=row.families,
            handoff_pair_rank=index + 1,
            family_count=row.family_count,
            clear_handoff_family_count=row.clear_handoff_family_count,
            ambiguous_switch_family_count=row.ambiguous_switch_family_count,
            severe_switch_family_count=row.severe_switch_family_count,
            mild_switch_family_count=row.mild_switch_family_count,
            severe_switch_share=row.severe_switch_share,
            mild_switch_share=row.mild_switch_share,
            mean_switch_severity_score=row.mean_switch_severity_score,
            mean_top_two_instability_driver_share=row.mean_top_two_instability_driver_share,
            handoff_pair_label=row.handoff_pair_label,
            switch_severity_mix_label=row.switch_severity_mix_label,
        )
        for index, row in enumerate(leaderboard_rows)
    )
    top_clear_pairs = tuple(
        row.driver_handoff for row in ranked_rows if row.handoff_pair_label == "recurring_clear_handoff"
    )
    top_ambiguous_pairs = tuple(
        row.driver_handoff for row in ranked_rows if row.handoff_pair_label == "recurring_ambiguous_switch_cluster"
    )
    top_severe_pairs = tuple(
        row.driver_handoff for row in ranked_rows if row.switch_severity_mix_label == "severe_switch_dominant"
    )
    top_mild_pairs = tuple(
        row.driver_handoff for row in ranked_rows if row.switch_severity_mix_label == "mild_switch_dominant"
    )
    return ranked_rows, top_clear_pairs, top_ambiguous_pairs, top_severe_pairs, top_mild_pairs


def build_forecast_scorecards(
    samples: Iterable[ForecastTrainingSample],
    *,
    min_rows_per_slice: int = 4,
    min_train_size: int = 2,
    n_splits: int = 2,
    cost_bps: float = 4.0,
    current_scan_rows: list[dict[str, object]] | None = None,
    dominance_threshold: float = 0.7,
    min_rows_per_market_slice: int = 2,
    max_market_rollups_per_segment: int = 3,
    recent_window_rows: int = 4,
    min_recent_rows: int = 3,
    min_future_journal_rows: int = 3,
    min_future_journal_share: float = 0.6,
    min_robust_horizons: int = 2,
    min_oos_independent_days: int = 3,
    min_oos_distinct_markets: int = 20,
    trend_recent_window_rows: int | None = None,
    include_family_trends: bool = True,
) -> ForecastScorecardSummary:
    ordered_input_samples = tuple(samples)
    grouped: dict[tuple[str, int], list[ForecastTrainingSample]] = {}
    for sample in ordered_input_samples:
        family = str(sample.feature_vector.family or "unknown")
        horizon = int(sample.horizon)
        grouped.setdefault((family, horizon), []).append(sample)

    scorecards: list[ForecastScorecard] = []
    skipped_slices: list[ForecastScorecardSkippedSlice] = []
    accepted_segment_keys: list[str] = []
    rejected_segment_keys: list[str] = []
    rejection_reason_counts: dict[str, int] = {}
    rejection_reasons_by_segment: dict[str, tuple[str, ...]] = {}
    dominance_warning_segments: list[str] = []
    market_rollup_segments: list[str] = []
    recent_support_segments: list[str] = []
    stale_segments: list[str] = []
    future_journal_support_segments: list[str] = []
    evidence_warning_segments: list[str] = []
    skipped_market_slices: list[ForecastScorecardSkippedMarketSlice] = []
    required_rows = max(2, int(min_rows_per_slice), int(min_train_size) + 1)
    required_market_rows = max(1, int(min_rows_per_market_slice))
    market_rollup_limit = max(1, int(max_market_rollups_per_segment))
    recent_window_size = max(1, int(recent_window_rows))
    required_recent_rows = max(1, int(min_recent_rows))
    required_future_journal_rows = max(1, int(min_future_journal_rows))
    required_future_journal_share = min(1.0, max(0.0, float(min_future_journal_share)))
    required_robust_horizons = max(2, int(min_robust_horizons))
    required_oos_independent_days = max(1, int(min_oos_independent_days))
    required_oos_distinct_markets = max(1, int(min_oos_distinct_markets))
    trend_recent_window_size = recent_window_size if trend_recent_window_rows is None else max(1, int(trend_recent_window_rows))

    for (family, horizon), grouped_samples in sorted(grouped.items(), key=lambda item: (item[0][0], item[0][1])):
        ordered_samples = sorted(grouped_samples, key=lambda sample: sample.timestamp)
        rows = len(ordered_samples)
        if rows < required_rows:
            skipped_slices.append(
                ForecastScorecardSkippedSlice(
                    family=family,
                    horizon=horizon,
                    rows=rows,
                    reason="insufficient_rows",
                )
            )
            continue

        market_counts: dict[str, int] = {}
        label_source_counts: dict[str, int] = {}
        for sample in ordered_samples:
            market_id = str(sample.feature_vector.market_id or "unknown")
            market_counts[market_id] = market_counts.get(market_id, 0) + 1
            label_source = str(sample.label_source or "unknown").strip() or "unknown"
            label_source_counts[label_source] = label_source_counts.get(label_source, 0) + 1
        dominant_market = None
        dominant_market_share = 0.0
        dominance_warning = None
        if market_counts:
            dominant_market, dominant_market_rows = max(market_counts.items(), key=lambda item: (item[1], item[0]))
            dominant_market_share = dominant_market_rows / rows
            if dominant_market_share >= max(0.0, float(dominance_threshold)):
                dominance_warning = "dominant_market_within_segment"

        evaluation = evaluate_forecast_model(
            ordered_samples,
            min_train_size=max(1, int(min_train_size)),
            n_splits=max(1, int(n_splits)),
            cost_bps=max(0.0, float(cost_bps)),
            current_scan_rows=current_scan_rows,
        )
        recent_rows = min(rows, recent_window_size)
        legacy_rows = max(0, rows - recent_rows)
        sufficient_recent_rows = recent_rows >= required_recent_rows
        staleness_warning = None
        if evaluation.accepted and not sufficient_recent_rows:
            staleness_warning = "insufficient_recent_rows"
        recency = ForecastScorecardRecencyDiagnostics(
            recent_rows=recent_rows,
            legacy_rows=legacy_rows,
            recent_row_share=(recent_rows / rows if rows else 0.0),
            sufficient_recent_rows=sufficient_recent_rows,
            staleness_warning=staleness_warning,
        )
        primary_label_source = None
        primary_label_source_share = 0.0
        if label_source_counts:
            primary_label_source, primary_label_rows = max(label_source_counts.items(), key=lambda item: (item[1], item[0]))
            primary_label_source_share = primary_label_rows / rows
        future_journal_rows = label_source_counts.get("future_journal", 0)
        future_journal_share = future_journal_rows / rows if rows else 0.0
        sufficient_future_journal_support = (
            future_journal_rows >= required_future_journal_rows
            and future_journal_share >= required_future_journal_share
        )
        evidence_warning = None
        if evaluation.accepted and not sufficient_future_journal_support:
            evidence_warning = "weak_future_journal_support"
        evidence = ForecastScorecardEvidenceDiagnostics(
            label_source_counts=label_source_counts,
            primary_label_source=primary_label_source,
            primary_label_source_share=primary_label_source_share,
            future_journal_rows=future_journal_rows,
            future_journal_share=future_journal_share,
            sufficient_future_journal_support=sufficient_future_journal_support,
            evidence_warning=evidence_warning,
        )
        scorecard_market_rollups: list[ForecastScorecardMarketRollup] = []
        scorecard_skipped_market_slices: list[ForecastScorecardSkippedMarketSlice] = []
        if evaluation.accepted:
            for market_id, market_rows in sorted(market_counts.items(), key=lambda item: (-item[1], item[0])):
                if market_rows < required_market_rows:
                    skipped_slice = ForecastScorecardSkippedMarketSlice(
                        family=family,
                        horizon=horizon,
                        market_id=market_id,
                        rows=market_rows,
                        reason="insufficient_market_rows",
                    )
                    scorecard_skipped_market_slices.append(skipped_slice)
                    skipped_market_slices.append(skipped_slice)
                    continue
                if len(scorecard_market_rollups) >= market_rollup_limit:
                    break
                scorecard_market_rollups.append(
                    ForecastScorecardMarketRollup(
                        market_id=market_id,
                        rows=market_rows,
                        row_share=market_rows / rows if rows else 0.0,
                    )
                )
        forecast_calibration = _build_scorecard_forecast_calibration(
            family=family,
            horizon=horizon,
            ordered_samples=ordered_samples,
            min_rows=required_rows,
            recent_window_rows=recent_window_size,
            min_recent_rows=required_recent_rows,
            cost_bps=max(0.0, float(cost_bps)),
        )
        forecast_oos_calibration_evidence = _build_forecast_oos_calibration_evidence(
            family=family,
            horizon=horizon,
            ordered_samples=ordered_samples,
            evaluation=evaluation,
            min_oos_independent_days=required_oos_independent_days,
            min_oos_distinct_markets=required_oos_distinct_markets,
        )
        calibration_shadow_experiment = _build_calibration_shadow_experiment(
            family=family,
            horizon=horizon,
            ordered_samples=ordered_samples,
            evaluation=evaluation,
            min_train_size=max(1, int(min_train_size)),
            n_splits=max(1, int(n_splits)),
            cost_bps=max(0.0, float(cost_bps)),
            current_scan_rows=current_scan_rows,
        )
        scorecards.append(
            ForecastScorecard(
                family=family,
                horizon=horizon,
                rows=rows,
                evaluation=evaluation,
                market_counts=market_counts,
                recency=recency,
                evidence=evidence,
                dominant_market=dominant_market,
                dominant_market_share=dominant_market_share,
                dominance_warning=dominance_warning,
                market_rollups=tuple(scorecard_market_rollups),
                skipped_market_slices=tuple(scorecard_skipped_market_slices),
                forecast_calibration=forecast_calibration,
                forecast_oos_calibration_evidence=forecast_oos_calibration_evidence,
                calibration_shadow_experiment=calibration_shadow_experiment,
            )
        )
        key = _segment_key(family, horizon)
        if evaluation.accepted:
            accepted_segment_keys.append(key)
            if scorecard_market_rollups:
                market_rollup_segments.append(key)
            if recency.sufficient_recent_rows:
                recent_support_segments.append(key)
            elif recency.staleness_warning is not None:
                stale_segments.append(key)
            if evidence.sufficient_future_journal_support:
                future_journal_support_segments.append(key)
            elif evidence.evidence_warning is not None:
                evidence_warning_segments.append(key)
        else:
            rejected_segment_keys.append(key)
            rejection_reasons = tuple(getattr(evaluation, "rejection_reasons", ()) or ("rejected_unknown_reason",))
            rejection_reasons_by_segment[key] = rejection_reasons
            for reason in rejection_reasons:
                rejection_reason_counts[reason] = rejection_reason_counts.get(reason, 0) + 1
        if dominance_warning is not None:
            dominance_warning_segments.append(key)

    (
        family_consistency,
        robust_families,
        consistency_warning_families,
        family_leaderboard,
        top_robust_families,
        top_warning_prone_families,
    ) = _summarize_family_rollups(scorecards, required_robust_horizons=required_robust_horizons)

    family_trends: tuple[ForecastFamilyTrendRow, ...] = ()
    top_improving_families: tuple[str, ...] = ()
    top_decaying_families: tuple[str, ...] = ()
    family_concentration_drift: tuple[ForecastFamilyConcentrationDriftRow, ...] = ()
    top_broadening_families: tuple[str, ...] = ()
    top_narrowing_families: tuple[str, ...] = ()
    family_dominant_market_churn: tuple[ForecastFamilyDominantMarketChurnRow, ...] = ()
    top_rotating_families: tuple[str, ...] = ()
    top_stable_core_families: tuple[str, ...] = ()
    family_support_core_overlap: tuple[ForecastFamilySupportCoreOverlapRow, ...] = ()
    top_support_rotation_families: tuple[str, ...] = ()
    top_stable_support_core_families: tuple[str, ...] = ()
    family_support_basket_stability: tuple[ForecastFamilySupportBasketStabilityRow, ...] = ()
    family_support_basket_balance_leaderboard: tuple[ForecastFamilySupportBasketBalanceLeaderboardRow, ...] = ()
    family_support_basket_balance_contributors: tuple[ForecastFamilySupportBasketBalanceContributorRow, ...] = ()
    family_support_basket_driver_concentration: tuple[ForecastFamilySupportBasketDriverConcentrationRow, ...] = ()
    family_support_basket_driver_persistence: tuple[ForecastFamilySupportBasketDriverPersistenceRow, ...] = ()
    family_support_basket_driver_switch_severity: tuple[ForecastFamilySupportBasketDriverSwitchSeverityRow, ...] = ()
    family_support_basket_driver_handoff: tuple[ForecastFamilySupportBasketDriverHandoffRow, ...] = ()
    family_support_basket_driver_handoff_pair_leaderboard: tuple[ForecastFamilySupportBasketDriverHandoffPairLeaderboardRow, ...] = ()
    top_weight_rotation_families: tuple[str, ...] = ()
    top_stable_balance_families: tuple[str, ...] = ()
    top_dominant_share_drift_families: tuple[str, ...] = ()
    top_dominance_warning_drift_families: tuple[str, ...] = ()
    top_mixed_driver_families: tuple[str, ...] = ()
    top_concentrated_driver_families: tuple[str, ...] = ()
    top_persistent_driver_families: tuple[str, ...] = ()
    top_driver_switching_families: tuple[str, ...] = ()
    top_severe_switch_families: tuple[str, ...] = ()
    top_mild_switch_families: tuple[str, ...] = ()
    top_clear_handoff_families: tuple[str, ...] = ()
    top_ambiguous_switch_families: tuple[str, ...] = ()
    top_recurring_clear_handoff_pairs: tuple[str, ...] = ()
    top_recurring_ambiguous_switch_pairs: tuple[str, ...] = ()
    top_severe_recurring_handoff_pairs: tuple[str, ...] = ()
    top_mild_recurring_handoff_pairs: tuple[str, ...] = ()
    if include_family_trends and scorecards:
        recent_samples = _select_recent_family_samples(
            grouped,
            trend_recent_window_rows=trend_recent_window_size,
        )
        recent_summary = build_forecast_scorecards(
            recent_samples,
            min_rows_per_slice=min_rows_per_slice,
            min_train_size=min_train_size,
            n_splits=n_splits,
            cost_bps=cost_bps,
            current_scan_rows=current_scan_rows,
            dominance_threshold=dominance_threshold,
            min_rows_per_market_slice=min_rows_per_market_slice,
            max_market_rollups_per_segment=max_market_rollups_per_segment,
            recent_window_rows=recent_window_rows,
            min_recent_rows=min_recent_rows,
            min_future_journal_rows=min_future_journal_rows,
            min_future_journal_share=min_future_journal_share,
            min_robust_horizons=min_robust_horizons,
            min_oos_independent_days=min_oos_independent_days,
            min_oos_distinct_markets=min_oos_distinct_markets,
            trend_recent_window_rows=trend_recent_window_size,
            include_family_trends=False,
        )
        (
            family_trends,
            top_improving_families,
            top_decaying_families,
        ) = _build_family_trends(
            full_family_consistency=family_consistency,
            full_family_leaderboard=family_leaderboard,
            recent_family_consistency=recent_summary.family_consistency,
            recent_family_leaderboard=recent_summary.family_leaderboard,
        )
        (
            family_concentration_drift,
            top_broadening_families,
            top_narrowing_families,
        ) = _build_family_concentration_drift(
            full_scorecards=scorecards,
            recent_scorecards=recent_summary.scorecards,
        )
        (
            family_dominant_market_churn,
            top_rotating_families,
            top_stable_core_families,
        ) = _build_family_dominant_market_churn(
            full_scorecards=scorecards,
            recent_scorecards=recent_summary.scorecards,
        )
        (
            family_support_core_overlap,
            top_support_rotation_families,
            top_stable_support_core_families,
        ) = _build_family_support_core_overlap(
            full_scorecards=scorecards,
            recent_scorecards=recent_summary.scorecards,
        )
        (
            family_support_basket_stability,
            top_weight_rotation_families,
            top_stable_balance_families,
        ) = _build_family_support_basket_stability(
            support_core_rows=family_support_core_overlap,
            concentration_rows=family_concentration_drift,
        )
        (
            family_support_basket_balance_leaderboard,
            top_weight_rotation_families,
            top_stable_balance_families,
        ) = _build_family_support_basket_balance_leaderboard(
            family_support_basket_stability,
        )
        (
            family_support_basket_balance_contributors,
            top_dominant_share_drift_families,
            top_dominance_warning_drift_families,
        ) = _build_family_support_basket_balance_contributors(
            family_support_basket_balance_leaderboard,
        )
        (
            family_support_basket_driver_concentration,
            top_mixed_driver_families,
            top_concentrated_driver_families,
        ) = _build_family_support_basket_driver_concentration(
            family_support_basket_balance_contributors,
        )
        (
            family_support_basket_driver_persistence,
            top_persistent_driver_families,
            top_driver_switching_families,
        ) = _build_family_support_basket_driver_persistence(
            family_support_basket_driver_concentration,
        )
        (
            family_support_basket_driver_switch_severity,
            top_severe_switch_families,
            top_mild_switch_families,
        ) = _build_family_support_basket_driver_switch_severity(
            family_support_basket_driver_persistence,
        )
        (
            family_support_basket_driver_handoff,
            top_clear_handoff_families,
            top_ambiguous_switch_families,
        ) = _build_family_support_basket_driver_handoff(
            family_support_basket_driver_switch_severity,
        )
        (
            family_support_basket_driver_handoff_pair_leaderboard,
            top_recurring_clear_handoff_pairs,
            top_recurring_ambiguous_switch_pairs,
            top_severe_recurring_handoff_pairs,
            top_mild_recurring_handoff_pairs,
        ) = _build_family_support_basket_driver_handoff_pair_leaderboard(
            family_support_basket_driver_handoff,
        )

    (
        forecast_calibration_report,
        forecast_alpha_positive_segments,
        forecast_harmful_segments,
        forecast_insufficient_recent_segments,
    ) = _build_forecast_calibration_aggregate(scorecards)
    forecast_oos_calibration_report = _build_forecast_oos_calibration_aggregate(scorecards)

    return ForecastScorecardSummary(
        scorecards=tuple(scorecards),
        skipped_slices=tuple(skipped_slices),
        family_consistency=family_consistency,
        family_leaderboard=family_leaderboard,
        accepted_segment_keys=tuple(accepted_segment_keys),
        rejected_segment_keys=tuple(rejected_segment_keys),
        rejection_reason_counts=MappingProxyType(dict(sorted(rejection_reason_counts.items()))),
        rejection_reasons_by_segment=MappingProxyType(dict(sorted(rejection_reasons_by_segment.items()))),
        dominance_warning_segments=tuple(dominance_warning_segments),
        market_rollup_segments=tuple(market_rollup_segments),
        recent_support_segments=tuple(recent_support_segments),
        stale_segments=tuple(stale_segments),
        future_journal_support_segments=tuple(future_journal_support_segments),
        evidence_warning_segments=tuple(evidence_warning_segments),
        robust_families=robust_families,
        consistency_warning_families=consistency_warning_families,
        top_robust_families=top_robust_families,
        top_warning_prone_families=top_warning_prone_families,
        family_trends=family_trends,
        top_improving_families=top_improving_families,
        top_decaying_families=top_decaying_families,
        family_concentration_drift=family_concentration_drift,
        top_broadening_families=top_broadening_families,
        top_narrowing_families=top_narrowing_families,
        family_dominant_market_churn=family_dominant_market_churn,
        top_rotating_families=top_rotating_families,
        top_stable_core_families=top_stable_core_families,
        family_support_core_overlap=family_support_core_overlap,
        top_support_rotation_families=top_support_rotation_families,
        top_stable_support_core_families=top_stable_support_core_families,
        family_support_basket_stability=family_support_basket_stability,
        family_support_basket_balance_leaderboard=family_support_basket_balance_leaderboard,
        family_support_basket_balance_contributors=family_support_basket_balance_contributors,
        family_support_basket_driver_concentration=family_support_basket_driver_concentration,
        family_support_basket_driver_persistence=family_support_basket_driver_persistence,
        family_support_basket_driver_switch_severity=family_support_basket_driver_switch_severity,
        family_support_basket_driver_handoff=family_support_basket_driver_handoff,
        family_support_basket_driver_handoff_pair_leaderboard=family_support_basket_driver_handoff_pair_leaderboard,
        top_weight_rotation_families=top_weight_rotation_families,
        top_stable_balance_families=top_stable_balance_families,
        top_dominant_share_drift_families=top_dominant_share_drift_families,
        top_dominance_warning_drift_families=top_dominance_warning_drift_families,
        top_mixed_driver_families=top_mixed_driver_families,
        top_concentrated_driver_families=top_concentrated_driver_families,
        top_persistent_driver_families=top_persistent_driver_families,
        top_driver_switching_families=top_driver_switching_families,
        top_severe_switch_families=top_severe_switch_families,
        top_mild_switch_families=top_mild_switch_families,
        top_clear_handoff_families=top_clear_handoff_families,
        top_ambiguous_switch_families=top_ambiguous_switch_families,
        top_recurring_clear_handoff_pairs=top_recurring_clear_handoff_pairs,
        top_recurring_ambiguous_switch_pairs=top_recurring_ambiguous_switch_pairs,
        top_severe_recurring_handoff_pairs=top_severe_recurring_handoff_pairs,
        top_mild_recurring_handoff_pairs=top_mild_recurring_handoff_pairs,
        skipped_market_slices=tuple(skipped_market_slices),
        forecast_calibration_report=forecast_calibration_report,
        forecast_oos_calibration_report=forecast_oos_calibration_report,
        forecast_alpha_positive_segments=forecast_alpha_positive_segments,
        forecast_harmful_segments=forecast_harmful_segments,
        forecast_insufficient_recent_segments=forecast_insufficient_recent_segments,
    )
