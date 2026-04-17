from __future__ import annotations

from src.agents.coordinator import Coordinator
from src.agents.discovery_agent import DiscoveryAgent, Hypothesis
from src.agents.governance import GovernancePolicy
from src.agents.validation_agent import ValidationAgent, ValidationPolicy, ValidationResult
from src.live.safe_adapter import LiveSafetyConfig
from src.storage import InMemoryStorage


def _seed() -> tuple[Hypothesis, ...]:
    return (
        Hypothesis(
            hypothesis_id="h-wave3",
            title="wave3 candidate",
            rationale="drift+journal",
            confidence=0.95,
            metadata={"market_id": "m-wave3", "order_notional": "20", "family": "mean_reversion"},
        ),
    )


def _seed_pair() -> tuple[Hypothesis, ...]:
    return (
        Hypothesis(
            hypothesis_id="h-wave3-a",
            title="wave3 candidate A",
            rationale="drift+journal",
            confidence=0.95,
            metadata={"market_id": "m-wave3", "order_notional": "20", "family": "mean_reversion"},
        ),
        Hypothesis(
            hypothesis_id="h-wave3-b",
            title="wave3 candidate B",
            rationale="partial validator coverage",
            confidence=0.8,
            metadata={"market_id": "m-wave3", "order_notional": "15", "family": "momentum"},
        ),
    )


def test_coordinator_applies_drift_throttle_and_writes_decision_journal() -> None:
    storage = InMemoryStorage()
    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=_seed()),
        validation_agent=ValidationAgent(policy=ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)),
        governance_policy=GovernancePolicy(),
        live_safety_config=LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=("m-wave3",), max_order_notional=100.0),
        storage=storage,
    )

    record = coordinator.run_cycle(
        cycle_id=1,
        drift_metrics={
            "baseline_edge_bps": 20.0,
            "realized_edge_bps": 2.0,
            "baseline_fill_rate": 0.8,
            "realized_fill_rate": 0.2,
            "baseline_volatility": 0.3,
            "realized_volatility": 1.0,
        },
    )

    assert len(record.decisions) == 1
    assert record.decisions[0].score < 0.8
    assert record.decisions[0].decision in {"monitor", "reject"}

    assert len(record.decision_traces) == 1
    trace = record.decision_traces[0]
    assert trace.confidence_multiplier < 1.0
    assert trace.drift_score > 0.0

    journal = storage.list_decision_journal()
    assert len(journal) == 1
    assert journal[0].cycle_id == 1
    assert journal[0].hypothesis_id == "h-wave3"
    assert journal[0].decision == trace.governance_decision
    assert journal[0].live_reason == ",".join(trace.live_reasons)


def test_coordinator_handles_missing_validation_entries_fail_closed() -> None:
    class PartialValidationAgent:
        def __init__(self) -> None:
            self.policy = ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)

        def evaluate(self, hypotheses: list[Hypothesis]) -> list[ValidationResult]:
            first = hypotheses[0]
            return [
                ValidationResult(
                    hypothesis=first,
                    score=0.95,
                    decision="promote",
                    reason="partial validation coverage",
                )
            ]

    storage = InMemoryStorage()
    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=_seed_pair()),
        validation_agent=PartialValidationAgent(),
        governance_policy=GovernancePolicy(),
        live_safety_config=LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=("m-wave3",), max_order_notional=100.0),
        storage=storage,
    )

    record = coordinator.run_cycle(cycle_id=1)
    assert len(record.proposed) == 2
    assert len(record.decisions) == 2
    assert len(record.decision_traces) == 2

    by_id = {row.hypothesis.hypothesis_id: row for row in record.decisions}
    assert by_id["h-wave3-b"].decision == "reject"
    assert by_id["h-wave3-b"].reason == "validation_missing"

    traces = {row.hypothesis_id: row for row in record.decision_traces}
    assert traces["h-wave3-b"].governance_decision == "reject"
    assert traces["h-wave3-b"].live_allowed is False
    assert traces["h-wave3-b"].live_reasons == ("not_promoted_for_live",)


def test_coordinator_sanitizes_non_finite_validation_scores_fail_closed() -> None:
    class NonFiniteValidationAgent:
        def __init__(self) -> None:
            self.policy = ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)

        def evaluate(self, hypotheses: list[Hypothesis]) -> list[ValidationResult]:
            target = hypotheses[0]
            return [
                ValidationResult(
                    hypothesis=target,
                    score=float("nan"),
                    decision="promote",
                    reason="upstream score corrupted",
                )
            ]

    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=_seed()),
        validation_agent=NonFiniteValidationAgent(),
        governance_policy=GovernancePolicy(),
        live_safety_config=LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=("m-wave3",), max_order_notional=100.0),
    )

    record = coordinator.run_cycle(cycle_id=1)
    assert len(record.decisions) == 1
    assert record.decisions[0].score == 0.0
    assert record.decisions[0].decision == "reject"
    assert len(record.decision_traces) == 1
    assert record.decision_traces[0].validation_score == 0.0


def test_coordinator_treats_non_finite_drift_metrics_as_degraded_confidence() -> None:
    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=_seed()),
        validation_agent=ValidationAgent(policy=ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)),
        governance_policy=GovernancePolicy(),
        live_safety_config=LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=("m-wave3",), max_order_notional=100.0),
    )

    record = coordinator.run_cycle(
        cycle_id=1,
        drift_metrics={
            "baseline_edge_bps": float("nan"),
            "realized_edge_bps": float("nan"),
            "baseline_fill_rate": float("nan"),
            "realized_fill_rate": float("nan"),
            "baseline_volatility": float("nan"),
            "realized_volatility": float("nan"),
        },
    )

    assert len(record.decision_traces) == 1
    assert record.decision_traces[0].confidence_multiplier < 1.0
    assert record.decision_traces[0].drift_reasons
