from __future__ import annotations

from src.agents.coordinator import Coordinator
from src.agents.discovery_agent import DiscoveryAgent, Hypothesis
from src.agents.governance import GovernancePolicy
from src.agents.validation_agent import ValidationAgent, ValidationPolicy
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
