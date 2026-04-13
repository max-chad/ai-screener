# MVP Operations Runbook

## Single command simulation run
Use this command exactly (kept in sync with tests/e2e/test_pipeline_e2e.py):

`PYTHONPATH=. python -c "import json; from src.agents.coordinator import Coordinator; from src.agents.discovery_agent import DiscoveryAgent, Hypothesis; from src.agents.validation_agent import ValidationAgent, ValidationPolicy; seed=(Hypothesis(hypothesis_id='h1', title='Smoke', rationale='E2E smoke', confidence=0.9),); record=Coordinator(discovery_agent=DiscoveryAgent(seed_hypotheses=seed), validation_agent=ValidationAgent(policy=ValidationPolicy())).run_cycle(cycle_id=1); print(json.dumps({'cycle_id': record.cycle_id, 'decisions': len(record.decisions)}))"`

Expected: cycle_id == 1 and decisions > 0.

## Health checks
- `pytest -q`
- verify smoke command exits 0 and returns JSON

## Restart guidance
- restart process manager/systemd unit for ai-screener service
- rerun health checks above

## Log rotation and storage retention
- rotate app logs daily, keep 7 compressed files minimum
- prune simulation artifacts older than 14 days

## Deployment-specific assumptions
Systemd unit names and log paths are deployment-specific examples.
