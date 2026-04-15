from __future__ import annotations

from dataclasses import dataclass

from src.agents.validation_agent import ValidationPolicy
from src.storage import DecisionJournalEntry


@dataclass(slots=True, frozen=True)
class CalibrationConfig:
    target_promote_rate: float = 0.4
    tolerance: float = 0.1
    threshold_step: float = 0.05
    min_samples: int = 20

    def __post_init__(self) -> None:
        if not 0.0 <= self.target_promote_rate <= 1.0:
            raise ValueError("target_promote_rate must be within [0, 1]")
        if not 0.0 <= self.tolerance <= 1.0:
            raise ValueError("tolerance must be within [0, 1]")
        if not 0.0 < self.threshold_step <= 1.0:
            raise ValueError("threshold_step must be within (0, 1]")
        if self.min_samples <= 0:
            raise ValueError("min_samples must be positive")


@dataclass(slots=True, frozen=True)
class CalibrationReport:
    sample_size: int
    promote_rate: float
    target_rate: float
    action: str
    note: str


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def calibrate_validation_policy(
    *,
    entries: list[DecisionJournalEntry],
    current_policy: ValidationPolicy,
    config: CalibrationConfig,
) -> tuple[ValidationPolicy, CalibrationReport]:
    sample_size = len(entries)
    if sample_size < config.min_samples:
        return current_policy, CalibrationReport(
            sample_size=sample_size,
            promote_rate=0.0,
            target_rate=config.target_promote_rate,
            action="keep",
            note="insufficient_samples",
        )

    promote_rate = sum(1 for row in entries if row.decision == "promote") / sample_size
    lower = max(0.0, config.target_promote_rate - config.tolerance)
    upper = min(1.0, config.target_promote_rate + config.tolerance)

    promote = current_policy.promote_threshold
    monitor = current_policy.monitor_threshold
    gap = max(0.05, promote - monitor)

    action = "keep"
    note = "within_target_band"

    if promote_rate > upper:
        action = "tighten"
        note = "promote_rate_above_target"
        promote = _clamp01(promote + config.threshold_step)
        monitor = _clamp01(promote - gap)
    elif promote_rate < lower:
        action = "relax"
        note = "promote_rate_below_target"
        promote = _clamp01(promote - config.threshold_step)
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
    )
