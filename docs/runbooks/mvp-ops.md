# MVP Operations Runbook

## Purpose
Run a single smoke simulation cycle for the no-live-trading MVP pipeline.

## Single-command simulation smoke run
Use this command exactly (kept in sync with `tests/e2e/test_pipeline_e2e.py`):

`PYTHONPATH=. python -c "import json; from src.agents.coordinator import Coordinator; from src.agents.discovery_agent import DiscoveryAgent, Hypothesis; from src.agents.validation_agent import ValidationAgent, ValidationPolicy; seed=(Hypothesis(hypothesis_id='h1', title='Smoke', rationale='E2E smoke', confidence=0.9),); record=Coordinator(discovery_agent=DiscoveryAgent(seed_hypotheses=seed), validation_agent=ValidationAgent(policy=ValidationPolicy())).run_cycle(cycle_id=1); print(json.dumps({'cycle_id': record.cycle_id, 'decisions': len(record.decisions)}))"`

Expected output shape:
- `cycle_id` is `1`
- `decisions` is greater than `0`

## Deployment-specific assumptions (examples)
The following are examples only and may differ by environment:
- systemd unit name: `ai-screener.service`
- logs via journalctl: `journalctl -u ai-screener.service -f`
- file log path: `/var/log/ai-screener/app.log`
