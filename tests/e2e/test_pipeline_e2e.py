from __future__ import annotations

import json
import subprocess

SIMULATION_RUN_COMMAND = (
    "PYTHONPATH=. python -c \"import json; from src.agents.coordinator import Coordinator; "
    "from src.agents.discovery_agent import DiscoveryAgent, Hypothesis; "
    "from src.agents.governance import GovernancePolicy; "
    "from src.agents.validation_agent import ValidationAgent, ValidationPolicy; "
    "from src.live.safe_adapter import LiveSafetyConfig; "
    "seed=(Hypothesis(hypothesis_id='h1', title='Smoke', rationale='E2E smoke', confidence=0.9, metadata={'market_id':'m-safe','order_notional':'25'}),); "
    "record=Coordinator(discovery_agent=DiscoveryAgent(seed_hypotheses=seed), "
    "validation_agent=ValidationAgent(policy=ValidationPolicy()), "
    "governance_policy=GovernancePolicy(), "
    "live_safety_config=LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=('m-safe',), max_order_notional=100.0)).run_cycle(cycle_id=1); "
    "print(json.dumps({'cycle_id': record.cycle_id, 'decisions': len(record.decisions), 'governance_decisions': len(record.governance_decisions), 'live_allowed': sum(1 for d in record.live_decisions if d.allowed), 'regime_state': record.regime_decision.state if record.regime_decision else 'unknown', 'decision_traces': len(record.decision_traces), 'trace_has_market': bool(record.decision_traces and record.decision_traces[0].market_id)}))\""
)


def test_pipeline_e2e_smoke() -> None:
    completed = subprocess.run(
        SIMULATION_RUN_COMMAND,
        shell=True,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )

    payload = json.loads(completed.stdout.strip().splitlines()[-1])

    assert payload["cycle_id"] == 1
    assert payload["decisions"] > 0
    assert payload["governance_decisions"] > 0
    assert payload["live_allowed"] >= 0
    assert payload["regime_state"] in {"ok", "monitor", "halt"}
    assert payload["decision_traces"] == payload["decisions"]
    assert payload["trace_has_market"] is True
