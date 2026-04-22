from __future__ import annotations

from src.agents.coordinator import Coordinator
from src.agents.discovery_agent import DiscoveryAgent, Hypothesis
from src.agents.governance import GovernancePolicy
from src.agents.validation_agent import ValidationAgent, ValidationPolicy
from src.live.safe_adapter import LiveSafetyConfig


def _seed() -> tuple[Hypothesis, ...]:
    return (
        Hypothesis(
            hypothesis_id="h-live",
            title="live candidate",
            rationale="for safety flow",
            confidence=0.95,
            metadata={
                "market_id": "m-safe",
                "order_notional": "50",
                "trade_side": "buy",
                "family": "spread_dislocation_mean_reversion",
                "token_id": "tok-safe",
                "reference_price": "0.45",
                "liquidity_score": "0.7",
                "volume": "12000",
            },
        ),
    )


def test_coordinator_applies_governance_and_live_gate() -> None:
    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=_seed()),
        validation_agent=ValidationAgent(policy=ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)),
        governance_policy=GovernancePolicy(max_daily_drawdown_bps=120),
        live_safety_config=LiveSafetyConfig(
            enabled=True,
            kill_switch=False,
            allowed_markets=("m-safe",),
            max_order_notional=100.0,
        ),
    )

    record = coordinator.run_cycle(cycle_id=1)

    assert len(record.governance_decisions) == 1
    assert record.governance_decisions[0].decision == "promote"
    assert len(record.live_decisions) == 1
    assert record.live_decisions[0].allowed is True


def test_coordinator_blocks_live_path_on_halt_regime() -> None:
    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=_seed()),
        validation_agent=ValidationAgent(policy=ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)),
        governance_policy=GovernancePolicy(),
        live_safety_config=LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=("m-safe",)),
    )

    record = coordinator.run_cycle(cycle_id=1, regime_metrics={"volatility": 0.95, "spread_bps": 140, "depth_score": 0.1, "fill_rate": 0.15, "edge_decay_bps": 90})

    assert record.regime_decision is not None
    assert record.regime_decision.state == "halt"
    assert len(record.governance_decisions) == 1
    assert record.governance_decisions[0].decision == "reject"
    assert record.live_decisions == ()


def test_coordinator_emits_decision_trace_for_explainability() -> None:
    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=_seed()),
        validation_agent=ValidationAgent(policy=ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)),
        governance_policy=GovernancePolicy(max_daily_drawdown_bps=200),
        live_safety_config=LiveSafetyConfig(enabled=False, kill_switch=True),
    )

    record = coordinator.run_cycle(cycle_id=1)

    assert len(record.decision_traces) == 1
    trace = record.decision_traces[0]
    assert trace.hypothesis_id == "h-live"
    assert trace.validation_decision in {"promote", "monitor", "reject"}
    assert trace.governance_decision in {"promote", "monitor", "reject"}
    assert trace.regime_state in {"ok", "monitor", "halt"}
    assert "live_trading_disabled" in trace.live_reasons


def test_coordinator_blocks_non_finite_order_notional_in_live_path() -> None:
    seed = (
        Hypothesis(
            hypothesis_id="h-live-nan",
            title="live candidate invalid notional",
            rationale="non-finite order notional must fail-closed",
            confidence=0.95,
            metadata={"market_id": "m-safe", "order_notional": "nan", "trade_side": "buy"},
        ),
    )

    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=seed),
        validation_agent=ValidationAgent(policy=ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)),
        governance_policy=GovernancePolicy(max_daily_drawdown_bps=120),
        live_safety_config=LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=("m-safe",), max_order_notional=100.0),
    )

    record = coordinator.run_cycle(cycle_id=1)
    assert len(record.live_decisions) == 1
    assert record.live_decisions[0].allowed is False
    assert "order_notional_not_finite" in record.live_decisions[0].reasons


def test_coordinator_blocks_live_path_when_direction_is_uninferred() -> None:
    seed = (
        Hypothesis(
            hypothesis_id="h-live-unknown-side",
            title="unknown direction",
            rationale="missing side must fail closed",
            confidence=0.95,
            metadata={"market_id": "m-safe", "order_notional": "20"},
        ),
    )

    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=seed),
        validation_agent=ValidationAgent(policy=ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)),
        governance_policy=GovernancePolicy(max_daily_drawdown_bps=120),
        live_safety_config=LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=("m-safe",), max_order_notional=100.0),
    )

    record = coordinator.run_cycle(cycle_id=1)

    assert len(record.live_decisions) == 1
    assert record.live_decisions[0].allowed is False
    assert record.live_decisions[0].reasons == ("direction_uninferred",)



def test_coordinator_never_promotes_monitor_only_hypothesis_even_with_lower_promote_threshold() -> None:
    seed = (
        Hypothesis(
            hypothesis_id="h-monitor-only",
            title="monitor only structural row",
            rationale="should never promote",
            confidence=0.79,
            metadata={
                "market_id": "m-safe",
                "order_notional": "20",
                "trade_side": "buy",
                "monitor_only": "true",
            },
        ),
    )

    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=seed),
        validation_agent=ValidationAgent(policy=ValidationPolicy(promote_threshold=0.75, monitor_threshold=0.5)),
        live_safety_config=LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=("m-safe",), max_order_notional=100.0),
    )

    record = coordinator.run_cycle(cycle_id=1)

    assert record.promoted == ()
    assert len(record.monitored) == 1
    assert record.governance_decisions[0].decision == "monitor"
    assert record.live_decisions == ()
    assert record.decision_traces[0].validation_decision == "monitor"
