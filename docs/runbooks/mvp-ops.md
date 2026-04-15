# MVP Operations Runbook

## Single command simulation run
Use this command exactly (kept in sync with tests/e2e/test_pipeline_e2e.py):

`PYTHONPATH=. python -c "import json; from src.agents.coordinator import Coordinator; from src.agents.discovery_agent import DiscoveryAgent, Hypothesis; from src.agents.governance import GovernancePolicy; from src.agents.validation_agent import ValidationAgent, ValidationPolicy; from src.live.safe_adapter import LiveSafetyConfig; from src.storage import InMemoryStorage; seed=(Hypothesis(hypothesis_id='h1', title='Smoke', rationale='E2E smoke', confidence=0.9, metadata={'market_id':'m-safe','order_notional':'25','family':'mean_reversion'}),); storage=InMemoryStorage(); record=Coordinator(discovery_agent=DiscoveryAgent(seed_hypotheses=seed), validation_agent=ValidationAgent(policy=ValidationPolicy()), governance_policy=GovernancePolicy(), live_safety_config=LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=('m-safe',), max_order_notional=100.0), storage=storage).run_cycle(cycle_id=1, drift_metrics={'baseline_edge_bps':20,'realized_edge_bps':18,'baseline_fill_rate':0.8,'realized_fill_rate':0.79,'baseline_volatility':0.3,'realized_volatility':0.31}); print(json.dumps({'cycle_id': record.cycle_id, 'decisions': len(record.decisions), 'governance_decisions': len(record.governance_decisions), 'live_allowed': sum(1 for d in record.live_decisions if d.allowed), 'regime_state': record.regime_decision.state if record.regime_decision else 'unknown', 'decision_traces': len(record.decision_traces), 'trace_has_market': bool(record.decision_traces and record.decision_traces[0].market_id), 'confidence_multiplier': record.decision_traces[0].confidence_multiplier if record.decision_traces else 0.0, 'journal_entries': len(storage.list_decision_journal())}))"`

Expected:
- cycle_id == 1
- decisions > 0
- governance_decisions > 0
- regime_state in {ok, monitor, halt}
- decision_traces == decisions
- trace_has_market == true
- confidence_multiplier in (0, 1]
- journal_entries == decisions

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
