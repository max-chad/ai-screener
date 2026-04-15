from __future__ import annotations

import pytest

from src.agents.coordinator import Coordinator
from src.agents.discovery_agent import DiscoveryAgent, Hypothesis
from src.agents.governance import GovernancePolicy
from src.agents.validation_agent import ValidationAgent, ValidationPolicy
from src.live.safe_adapter import LiveSafetyConfig
from src.storage import DecisionJournalEntry, InMemoryStorage
from src.validation.calibration import CalibrationConfig


def _seed() -> tuple[Hypothesis, ...]:
    return (
        Hypothesis(
            hypothesis_id="h-auto-cal",
            title="auto calibration candidate",
            rationale="check scheduler",
            confidence=0.82,
            metadata={"market_id": "m-auto", "order_notional": "10", "family": "mean_reversion"},
        ),
    )


def test_coordinator_auto_applies_calibration_by_cycle_schedule() -> None:
    storage = InMemoryStorage()
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h1", "m1", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(2, "h2", "m1", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(3, "h3", "m2", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(4, "h4", "m2", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(5, "h5", "m3", "monitor", "ok", 0.7, 0.7, "monitor", False),
        ]
    )

    validator = ValidationAgent(policy=ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5))
    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=_seed()),
        validation_agent=validator,
        governance_policy=GovernancePolicy(),
        live_safety_config=LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=("m-auto",), max_order_notional=100.0),
        storage=storage,
        auto_calibration_config=CalibrationConfig(target_promote_rate=0.4, tolerance=0.05, threshold_step=0.05, min_samples=5),
        auto_calibration_every_n_cycles=3,
        auto_calibration_window_cycles=10,
    )

    record = coordinator.run_cycle(cycle_id=6)

    assert validator.policy.promote_threshold == pytest.approx(0.85)
    assert record.calibration_report is not None
    assert record.calibration_report.action == "tighten"
    assert record.decisions[0].decision == "monitor"
