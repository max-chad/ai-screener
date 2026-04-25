from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable

from src.agents.validation_agent import ValidationPolicy
from src.storage import DecisionJournalEntry


_FORECAST_EPSILON = 1e-6


@dataclass(slots=True, frozen=True)
class ForecastCalibrationObservation:
    family: str
    horizon: int
    timestamp: int | float
    market_probability: float
    hybrid_probability: float
    realized_probability: float
    forecast_accepted: bool
    net_pnl_bps: float | None = None


@dataclass(slots=True, frozen=True)
class ForecastCalibrationBucket:
    bucket_index: int
    lower_bound: float
    upper_bound: float
    rows: int
    mean_market_probability: float
    mean_hybrid_probability: float
    realized_rate: float
    market_baseline_brier: float
    hybrid_model_brier: float
    brier_improvement: float


@dataclass(slots=True, frozen=True)
class ForecastCalibrationReport:
    family: str
    horizon: int
    rows: int
    recent_rows: int
    sufficient_recent_rows: bool
    market_baseline_brier: float
    hybrid_model_brier: float
    brier_improvement: float
    market_baseline_log_loss: float
    hybrid_model_log_loss: float
    log_loss_improvement: float
    calibration_bucket_count: int
    calibration_buckets: tuple[ForecastCalibrationBucket, ...]
    accepted_mean_net_pnl_bps: float | None
    rejected_mean_net_pnl_bps: float | None
    accepted_vs_rejected_pnl_delta: float | None
    family_horizon_calibration_label: str
    full_history_calibration_label: str
    recent_history_calibration_label: str
    recent_brier_improvement: float | None
    recent_log_loss_improvement: float | None
    advisory_only: bool = True
    not_for_runtime_policy: bool = True


def _finite_float(value: object) -> float | None:
    try:
        numeric = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return numeric if math.isfinite(numeric) else None


def _mean_float(values: Iterable[float]) -> float:
    items = tuple(values)
    return sum(items) / len(items) if items else 0.0


def _safe_int(value: object, default: int = 0, *, minimum: int | None = None) -> int:
    try:
        numeric = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        result = default
    else:
        result = int(numeric) if math.isfinite(numeric) else default
    if minimum is not None:
        result = max(minimum, result)
    return result


def _clamp_probability(value: object) -> float | None:
    numeric = _finite_float(value)
    if numeric is None:
        return None
    return min(1.0, max(0.0, numeric))


def _forecast_log_loss(prediction: float, outcome: float) -> float:
    clipped = min(1.0 - _FORECAST_EPSILON, max(_FORECAST_EPSILON, prediction))
    return -(outcome * math.log(clipped) + (1.0 - outcome) * math.log(1.0 - clipped))


def _non_empty_probability_bucket_count(predictions: Iterable[float], bucket_count: int) -> int:
    bucket_total = _safe_int(bucket_count, 1, minimum=1)
    indexes = {min(bucket_total - 1, max(0, int(prediction * bucket_total))) for prediction in predictions}
    return len(indexes)


def _build_forecast_calibration_buckets(
    observations: tuple[ForecastCalibrationObservation, ...],
    *,
    probability_bucket_count: int,
) -> tuple[ForecastCalibrationBucket, ...]:
    bucket_total = _safe_int(probability_bucket_count, 1, minimum=1)
    grouped: dict[int, list[ForecastCalibrationObservation]] = {}
    for observation in observations:
        index = min(bucket_total - 1, max(0, int(observation.hybrid_probability * bucket_total)))
        grouped.setdefault(index, []).append(observation)

    buckets: list[ForecastCalibrationBucket] = []
    for index, rows in sorted(grouped.items()):
        lower = index / bucket_total
        upper = (index + 1) / bucket_total
        market_brier = _mean_float(
            (row.market_probability - row.realized_probability) ** 2 for row in rows
        )
        hybrid_brier = _mean_float(
            (row.hybrid_probability - row.realized_probability) ** 2 for row in rows
        )
        buckets.append(
            ForecastCalibrationBucket(
                bucket_index=index,
                lower_bound=lower,
                upper_bound=upper,
                rows=len(rows),
                mean_market_probability=_mean_float(row.market_probability for row in rows),
                mean_hybrid_probability=_mean_float(row.hybrid_probability for row in rows),
                realized_rate=_mean_float(row.realized_probability for row in rows),
                market_baseline_brier=market_brier,
                hybrid_model_brier=hybrid_brier,
                brier_improvement=market_brier - hybrid_brier,
            )
        )
    return tuple(buckets)


def label_forecast_calibration_metrics(
    *,
    rows: int,
    min_rows: int,
    brier_improvement: float,
    log_loss_improvement: float,
    accepted_vs_rejected_pnl_delta: float | None = None,
) -> str:
    if rows < _safe_int(min_rows, 1, minimum=1):
        return "insufficient_evidence"
    if brier_improvement > 0.0 and log_loss_improvement > 0.0:
        if accepted_vs_rejected_pnl_delta is None or accepted_vs_rejected_pnl_delta >= 0.0:
            return "alpha_positive"
        return "risk_reducing_only"
    if brier_improvement < 0.0 or log_loss_improvement < 0.0:
        return "forecast_harmful"
    if accepted_vs_rejected_pnl_delta is not None and accepted_vs_rejected_pnl_delta < 0.0:
        return "forecast_harmful"
    return "mixed_or_neutral"


def _normalize_forecast_observation(
    observation: ForecastCalibrationObservation,
) -> ForecastCalibrationObservation | None:
    market_probability = _clamp_probability(observation.market_probability)
    hybrid_probability = _clamp_probability(observation.hybrid_probability)
    realized_probability = _clamp_probability(observation.realized_probability)
    if market_probability is None or hybrid_probability is None or realized_probability is None:
        return None
    timestamp = _finite_float(observation.timestamp)
    net_pnl_bps = _finite_float(observation.net_pnl_bps)
    return ForecastCalibrationObservation(
        family=str(observation.family or "unknown").strip() or "unknown",
        horizon=_safe_int(observation.horizon, 0),
        timestamp=timestamp if timestamp is not None else 0,
        market_probability=market_probability,
        hybrid_probability=hybrid_probability,
        realized_probability=realized_probability,
        forecast_accepted=bool(observation.forecast_accepted),
        net_pnl_bps=net_pnl_bps,
    )


def build_forecast_calibration_report(
    observations: Iterable[ForecastCalibrationObservation],
    *,
    probability_bucket_count: int = 5,
    min_rows: int = 4,
    recent_window_rows: int = 4,
    min_recent_rows: int = 3,
) -> ForecastCalibrationReport:
    ordered = tuple(
        sorted(
            (normalized for row in observations if (normalized := _normalize_forecast_observation(row)) is not None),
            key=lambda row: row.timestamp,
        )
    )
    family = ordered[0].family if ordered else "unknown"
    horizon = ordered[0].horizon if ordered else 0
    rows = len(ordered)
    recent_window_size = _safe_int(recent_window_rows, 1, minimum=1)
    recent = ordered[-recent_window_size:]
    recent_rows = len(recent)
    sufficient_recent_rows = recent_rows >= _safe_int(min_recent_rows, 1, minimum=1)

    market_brier = _mean_float((row.market_probability - row.realized_probability) ** 2 for row in ordered)
    hybrid_brier = _mean_float((row.hybrid_probability - row.realized_probability) ** 2 for row in ordered)
    brier_improvement = market_brier - hybrid_brier
    market_log_loss = _mean_float(_forecast_log_loss(row.market_probability, row.realized_probability) for row in ordered)
    hybrid_log_loss = _mean_float(_forecast_log_loss(row.hybrid_probability, row.realized_probability) for row in ordered)
    log_loss_improvement = market_log_loss - hybrid_log_loss

    accepted_pnls = tuple(
        row.net_pnl_bps for row in ordered if row.forecast_accepted and row.net_pnl_bps is not None
    )
    rejected_pnls = tuple(
        row.net_pnl_bps for row in ordered if not row.forecast_accepted and row.net_pnl_bps is not None
    )
    accepted_mean = _mean_float(accepted_pnls) if accepted_pnls else None
    rejected_mean = _mean_float(rejected_pnls) if rejected_pnls else None
    pnl_delta = accepted_mean - rejected_mean if accepted_mean is not None and rejected_mean is not None else None

    full_label = label_forecast_calibration_metrics(
        rows=rows,
        min_rows=min_rows,
        brier_improvement=brier_improvement,
        log_loss_improvement=log_loss_improvement,
        accepted_vs_rejected_pnl_delta=pnl_delta,
    )
    if sufficient_recent_rows:
        recent_market_brier = _mean_float(
            (row.market_probability - row.realized_probability) ** 2 for row in recent
        )
        recent_hybrid_brier = _mean_float(
            (row.hybrid_probability - row.realized_probability) ** 2 for row in recent
        )
        recent_brier_improvement = recent_market_brier - recent_hybrid_brier
        recent_market_log_loss = _mean_float(
            _forecast_log_loss(row.market_probability, row.realized_probability) for row in recent
        )
        recent_hybrid_log_loss = _mean_float(
            _forecast_log_loss(row.hybrid_probability, row.realized_probability) for row in recent
        )
        recent_log_loss_improvement = recent_market_log_loss - recent_hybrid_log_loss
        recent_label = label_forecast_calibration_metrics(
            rows=recent_rows,
            min_rows=_safe_int(min_recent_rows, 1, minimum=1),
            brier_improvement=recent_brier_improvement,
            log_loss_improvement=recent_log_loss_improvement,
            accepted_vs_rejected_pnl_delta=pnl_delta,
        )
        family_label = recent_label
    else:
        recent_brier_improvement = None
        recent_log_loss_improvement = None
        recent_label = "insufficient_recent_window"
        family_label = recent_label if rows >= _safe_int(min_rows, 1, minimum=1) else "insufficient_evidence"

    buckets = _build_forecast_calibration_buckets(ordered, probability_bucket_count=probability_bucket_count)
    return ForecastCalibrationReport(
        family=family,
        horizon=horizon,
        rows=rows,
        recent_rows=recent_rows,
        sufficient_recent_rows=sufficient_recent_rows,
        market_baseline_brier=market_brier,
        hybrid_model_brier=hybrid_brier,
        brier_improvement=brier_improvement,
        market_baseline_log_loss=market_log_loss,
        hybrid_model_log_loss=hybrid_log_loss,
        log_loss_improvement=log_loss_improvement,
        calibration_bucket_count=_non_empty_probability_bucket_count(
            (row.hybrid_probability for row in ordered),
            probability_bucket_count,
        ),
        calibration_buckets=buckets,
        accepted_mean_net_pnl_bps=accepted_mean,
        rejected_mean_net_pnl_bps=rejected_mean,
        accepted_vs_rejected_pnl_delta=pnl_delta,
        family_horizon_calibration_label=family_label,
        full_history_calibration_label=full_label,
        recent_history_calibration_label=recent_label,
        recent_brier_improvement=recent_brier_improvement,
        recent_log_loss_improvement=recent_log_loss_improvement,
    )


@dataclass(slots=True, frozen=True)
class CalibrationConfig:
    target_promote_rate: float = 0.4
    tolerance: float = 0.1
    threshold_step: float = 0.05
    max_step_budget: float = 0.05
    min_samples: int = 20
    anti_oscillation_guard: bool = True

    def __post_init__(self) -> None:
        if not 0.0 <= self.target_promote_rate <= 1.0:
            raise ValueError("target_promote_rate must be within [0, 1]")
        if not 0.0 <= self.tolerance <= 1.0:
            raise ValueError("tolerance must be within [0, 1]")
        if not 0.0 < self.threshold_step <= 1.0:
            raise ValueError("threshold_step must be within (0, 1]")
        if not 0.0 < self.max_step_budget <= 1.0:
            raise ValueError("max_step_budget must be within (0, 1]")
        if self.min_samples <= 0:
            raise ValueError("min_samples must be positive")


@dataclass(slots=True, frozen=True)
class CalibrationReport:
    sample_size: int
    promote_rate: float
    target_rate: float
    action: str
    note: str
    applied_step: float = 0.0


@dataclass(slots=True, frozen=True)
class CalibrationStability:
    keep_streak: int
    oscillation_count: int
    stuck_keep_alarm: bool


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _latest_direction(reports: list[CalibrationReport] | None) -> str | None:
    if not reports:
        return None
    for report in reversed(reports):
        if report.action in {"tighten", "relax"}:
            return report.action
    return None


def calibrate_validation_policy(
    *,
    entries: list[DecisionJournalEntry],
    current_policy: ValidationPolicy,
    config: CalibrationConfig,
    previous_reports: list[CalibrationReport] | None = None,
) -> tuple[ValidationPolicy, CalibrationReport]:
    sample_size = len(entries)
    if sample_size < config.min_samples:
        return current_policy, CalibrationReport(
            sample_size=sample_size,
            promote_rate=0.0,
            target_rate=config.target_promote_rate,
            action="keep",
            note="insufficient_samples",
            applied_step=0.0,
        )

    promote_rate = sum(1 for row in entries if row.decision == "promote") / sample_size
    lower = max(0.0, config.target_promote_rate - config.tolerance)
    upper = min(1.0, config.target_promote_rate + config.tolerance)

    promote = current_policy.promote_threshold
    monitor = current_policy.monitor_threshold
    gap = max(0.05, promote - monitor)

    action = "keep"
    note = "within_target_band"
    desired_direction: str | None = None

    if promote_rate > upper:
        desired_direction = "tighten"
    elif promote_rate < lower:
        desired_direction = "relax"

    if desired_direction is not None:
        latest_direction = _latest_direction(previous_reports)
        if (
            config.anti_oscillation_guard
            and latest_direction is not None
            and latest_direction != desired_direction
        ):
            return current_policy, CalibrationReport(
                sample_size=sample_size,
                promote_rate=promote_rate,
                target_rate=config.target_promote_rate,
                action="keep",
                note="anti_oscillation_guard",
                applied_step=0.0,
            )

        action = desired_direction
        step = min(config.threshold_step, config.max_step_budget)
        if action == "tighten":
            note = "promote_rate_above_target"
            promote = _clamp01(promote + step)
            monitor = _clamp01(promote - gap)
        else:
            note = "promote_rate_below_target"
            promote = _clamp01(promote - step)
            monitor = _clamp01(min(monitor, promote - 0.05))

    if monitor > promote:
        monitor = max(0.0, promote - 0.05)

    tuned = ValidationPolicy(promote_threshold=promote, monitor_threshold=monitor)
    return tuned, CalibrationReport(
        sample_size=sample_size,
        promote_rate=promote_rate,
        target_rate=config.target_promote_rate,
        action=action,
        note=note,
        applied_step=abs(tuned.promote_threshold - current_policy.promote_threshold),
    )


def evaluate_calibration_stability(
    reports: list[CalibrationReport],
    *,
    stuck_keep_threshold: int = 3,
) -> CalibrationStability:
    keep_streak = 0
    for report in reversed(reports):
        if report.action == "keep":
            keep_streak += 1
        else:
            break

    directions = [row.action for row in reports if row.action in {"tighten", "relax"}]
    oscillation_count = 0
    for prev, curr in zip(directions, directions[1:], strict=False):
        if prev != curr:
            oscillation_count += 1

    return CalibrationStability(
        keep_streak=keep_streak,
        oscillation_count=oscillation_count,
        stuck_keep_alarm=keep_streak >= stuck_keep_threshold,
    )
