from __future__ import annotations

import json
import subprocess

SIMULATION_RUN_COMMAND = (
    "PYTHONPATH=. python -c \"import json; from src.agents.coordinator import Coordinator; "
    "from src.agents.discovery_agent import DiscoveryAgent, Hypothesis; "
    "from src.agents.validation_agent import ValidationAgent, ValidationPolicy; "
    "seed=(Hypothesis(hypothesis_id='h1', title='Smoke', rationale='E2E smoke', confidence=0.9),); "
    "record=Coordinator(discovery_agent=DiscoveryAgent(seed_hypotheses=seed), "
    "validation_agent=ValidationAgent(policy=ValidationPolicy())).run_cycle(cycle_id=1); "
    "print(json.dumps({'cycle_id': record.cycle_id, 'decisions': len(record.decisions)}))\""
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
