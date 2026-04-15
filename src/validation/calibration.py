from __future__ import annotations

from dataclasses import dataclass

from src.agents.validation_agent import ValidationPolicy
from src.storage import DecisionJournalEntry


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
