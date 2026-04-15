from __future__ import annotations

from src.agents.validation_agent import ValidationPolicy
from src.storage import DecisionJournalEntry
from src.validation.calibration import CalibrationConfig, calibrate_validation_policy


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
