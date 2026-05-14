from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from unittest.mock import Mock

import pytest

from src.agents.coordinator import Coordinator
from src.agents.discovery_agent import DiscoveryAgent, Hypothesis
from src.agents.validation_agent import ValidationAgent, ValidationPolicy


@dataclass(frozen=True)
class _Fixture:
    hypotheses: tuple[Hypothesis, ...]


def _make_fixture() -> _Fixture:
    return _Fixture(
        hypotheses=(
            Hypothesis(
                hypothesis_id="h1",
                title="Wide spread mean reversion",
                rationale="Spread wider than historical median",
                confidence=0.2,
            ),
            Hypothesis(
                hypothesis_id="h2",
                title="Event drift",
                rationale="Slow repricing after catalyst",
                confidence=0.55,
            ),
            Hypothesis(
                hypothesis_id="h3",
                title="Order-book imbalance",
                rationale="Persistent imbalance predicts movement",
                confidence=0.9,
            ),
        )
    )


def test_coordinator_runs_cycle_and_stores_decisions() -> None:
    fixture = _make_fixture()
    discovery = DiscoveryAgent(seed_hypotheses=fixture.hypotheses)
    validator = ValidationAgent(policy=ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5))
    coordinator = Coordinator(discovery_agent=discovery, validation_agent=validator)

    record = coordinator.run_cycle(cycle_id=1)

    assert len(record.proposed) == 3
    assert [result.decision for result in record.decisions] == ["reject", "monitor", "promote"]
    assert [h.hypothesis_id for h in record.rejected] == ["h1"]
    assert [h.hypothesis_id for h in record.monitored] == ["h2"]
    assert [h.hypothesis_id for h in record.promoted] == ["h3"]
    assert coordinator.history == (record,)


def test_coordinator_schedules_multiple_cycles_without_duplicate_ids() -> None:
    fixture = _make_fixture()
    discovery = DiscoveryAgent(seed_hypotheses=fixture.hypotheses)
    validator = ValidationAgent(policy=ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5))
    coordinator = Coordinator(discovery_agent=discovery, validation_agent=validator)

    first_batch = coordinator.run(cycles=2)
    second_batch = coordinator.run(cycles=2)

    assert [record.cycle_id for record in first_batch] == [1, 2]
    assert [record.cycle_id for record in second_batch] == [3, 4]
    assert [record.cycle_id for record in coordinator.history] == [1, 2, 3, 4]


def test_coordinator_history_is_read_only_view() -> None:
    fixture = _make_fixture()
    discovery = DiscoveryAgent(seed_hypotheses=fixture.hypotheses)
    validator = ValidationAgent(policy=ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5))
    coordinator = Coordinator(discovery_agent=discovery, validation_agent=validator)

    coordinator.run(cycles=1)
    exposed_history = coordinator.history

    with pytest.raises(AttributeError):
        exposed_history.append("tamper")

    assert len(coordinator.history) == 1


@pytest.mark.parametrize(
    ("promote_threshold", "monitor_threshold"),
    [(-0.1, 0.5), (1.1, 0.5), (0.8, -0.1), (0.8, 1.1)],
)
def test_validation_policy_rejects_thresholds_outside_unit_interval(
    promote_threshold: float,
    monitor_threshold: float,
) -> None:
    with pytest.raises(ValueError, match=r"within \[0, 1\]"):
        ValidationPolicy(promote_threshold=promote_threshold, monitor_threshold=monitor_threshold)


def test_validation_policy_requires_monitor_threshold_not_above_promote_threshold() -> None:
    with pytest.raises(ValueError, match="must be <="):
        ValidationPolicy(promote_threshold=0.4, monitor_threshold=0.5)


def test_hypothesis_metadata_is_immutable_snapshot() -> None:
    seed_metadata = {"source": "seed", "market": "POLY"}
    seed = Hypothesis(
        hypothesis_id="h1",
        title="meta",
        rationale="check",
        confidence=0.9,
        metadata=seed_metadata,
    )
    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=(seed,)),
        validation_agent=ValidationAgent(policy=ValidationPolicy()),
    )

    record = coordinator.run_cycle(cycle_id=1)
    metadata = record.proposed[0].metadata

    assert isinstance(metadata, MappingProxyType)
    assert metadata["source"] == "seed"
    assert metadata["cycle_id"] == "1"

    seed_metadata["source"] = "tampered"
    assert metadata["source"] == "seed"

    with pytest.raises(TypeError):
        metadata["new_key"] = "new_value"


def test_decision_journal_metadata_overlay_is_journal_only() -> None:
    hypothesis = Hypothesis(
        hypothesis_id="h-forecast",
        title="forecast candidate",
        rationale="low confidence should remain rejected by validation",
        confidence=0.2,
        metadata={
            "market_id": "m-forecast",
            "family": "spread_dislocation_mean_reversion",
            "reference_price": "0.42",
        },
    )

    class CapturingStorage:
        def __init__(self) -> None:
            self.entries = []

        def save_decision_journal(self, entries):
            self.entries.extend(entries)

        def list_decision_journal(self, cycle_id=None, *, max_rows=None):
            return list(self.entries)

    storage = CapturingStorage()
    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=(hypothesis,)),
        validation_agent=ValidationAgent(policy=ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)),
        storage=storage,
        decision_journal_metadata_by_hypothesis_id={
            "h-forecast": {
                "forecast_probability": "0.62",
                "model_probability": "0.61",
                "forecast_model_version": "advisory-v1",
                "forecast_accepted": "true",
            }
        },
    )

    record = coordinator.run_cycle(cycle_id=1)

    assert [result.decision for result in record.decisions] == ["reject"]
    assert record.proposed[0].metadata.get("forecast_probability") is None
    assert len(storage.entries) == 1
    entry = storage.entries[0]
    assert entry.forecast_probability == 0.62
    assert entry.model_probability == 0.61
    assert entry.forecast_model_version == "advisory-v1"
    assert entry.forecast_accepted is True


def test_decision_journal_marks_missing_advisory_probability_fail_closed() -> None:
    hypothesis = Hypothesis(
        hypothesis_id="h-no-forecast",
        title="No advisory probability",
        rationale="missing forecast metadata should be explicit",
        confidence=0.9,
        metadata={
            "market_id": "m-no-forecast",
            "family": "orderbook_imbalance_reversion",
            "reference_price": "0.42",
        },
    )

    class CapturingStorage:
        def __init__(self) -> None:
            self.entries = []

        def save_decision_journal(self, entries):
            self.entries.extend(entries)

        def list_decision_journal(self, cycle_id=None, *, max_rows=None):
            return list(self.entries)

    storage = CapturingStorage()
    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=(hypothesis,)),
        validation_agent=ValidationAgent(policy=ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)),
        storage=storage,
    )

    coordinator.run_cycle(cycle_id=1)

    assert len(storage.entries) == 1
    entry = storage.entries[0]
    assert entry.forecast_probability == 0.0
    assert entry.forecast_probability_available is False
    assert entry.forecast_probability_unavailable_reason == "no_advisory_forecast_probability_metadata"
    assert entry.forecast_gate_reason == "no_advisory_forecast_probability_metadata"


@pytest.mark.parametrize("cycles", [0, -1, -3])
def test_run_rejects_non_positive_cycle_count(cycles: int) -> None:
    fixture = _make_fixture()
    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=fixture.hypotheses),
        validation_agent=ValidationAgent(policy=ValidationPolicy()),
    )

    with pytest.raises(ValueError, match="cycles must be positive"):
        coordinator.run(cycles=cycles)


@pytest.mark.parametrize("cycle_id", [0, -1, -2])
def test_run_cycle_rejects_non_positive_cycle_id(cycle_id: int) -> None:
    fixture = _make_fixture()
    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=fixture.hypotheses),
        validation_agent=ValidationAgent(policy=ValidationPolicy()),
    )

    with pytest.raises(ValueError, match="cycle_id must be positive"):
        coordinator.run_cycle(cycle_id=cycle_id)


def test_run_cycle_rejects_duplicate_cycle_id() -> None:
    fixture = _make_fixture()
    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=fixture.hypotheses),
        validation_agent=ValidationAgent(policy=ValidationPolicy()),
    )

    coordinator.run_cycle(cycle_id=1)

    with pytest.raises(ValueError, match="already exists"):
        coordinator.run_cycle(cycle_id=1)


def test_mvp_cycle_execution_never_calls_live_trading_paths() -> None:
    fixture = _make_fixture()

    class StrictDiscoveryAgent(DiscoveryAgent):
        def place_order(self, _: object, __: object) -> None:
            raise AssertionError("no-live-trading invariant violated")

    class StrictValidationAgent(ValidationAgent):
        def execute_live_trade(self, _: object, __: object) -> None:
            raise AssertionError("no-live-trading invariant violated")

    discovery_impl = StrictDiscoveryAgent(seed_hypotheses=fixture.hypotheses)
    validator_impl = StrictValidationAgent(
        policy=ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)
    )
    discovery = Mock(spec_set=discovery_impl, wraps=discovery_impl)
    validator = Mock(spec_set=validator_impl, wraps=validator_impl)

    coordinator = Coordinator(discovery_agent=discovery, validation_agent=validator)

    records = coordinator.run(cycles=2)

    assert len(records) == 2
    assert all(len(record.decisions) == 3 for record in records)
    assert discovery.propose.call_count == 2
    assert validator.evaluate.call_count == 2
    discovery.place_order.assert_not_called()
    validator.execute_live_trade.assert_not_called()
