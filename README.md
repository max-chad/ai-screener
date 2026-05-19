# ai-screener

> **Status: research-base closeout.**
>
> This repository is preserved as a prediction-market alpha research base and
> safety/infrastructure prototype. The current alpha hypothesis is closed: it
> did not produce usable, positive after-cost candidates and must not be treated
> as a live or paper-trading strategy.

## Operator verdict

- Verdict: **CLOSE current alpha hypothesis**.
- Confidence: **high**.
- Current use: reusable research infrastructure, artifacts, and guardrails.
- Forbidden use: live trading, funding, paper expansion, or runtime policy
  relaxation without a separately approved new hypothesis and proof plan.

The latest machine-readable closeout path is in
`scripts/analyze_money_readiness_snapshot.py` and the closeout report is in
`docs/reports/2026-05-19-ai-screener-closeout.md`.

Current audited state from the final bounded proof/disproof:

- `money_printing_ready=false`
- `readiness_percent=0`
- `usable_source_candidate_row_count=0`
- `alpha_map_positive_edge_candidate_count=0`
- `paper_candidate_pool_additions_ready_count=0`
- `candidate_shortfall_after_generation=5`
- `project_closeout_review_recommended=true`
- `recommended_operator_decision=close_or_radically_pivot_project_before_more_engineering`

## What this repo is still good for

Preserve and reuse these patterns in future projects:

- fail-closed paper/live/funding/runtime authorization;
- after-cost EV gates and explicit fee/tick/min-size validation;
- paper markout and lower-confidence-bound review;
- family/segment quarantine after negative paper evidence;
- artifact-first observe-only research loops;
- source-provenance and identity guards;
- machine-readable kill criteria;
- tests that prevent hostile source payloads from authorizing execution.

## What is closed

Do not continue the current alpha treadmill:

- cross-venue identity repair as a presumed hidden edge;
- same-venue strict-FV/spread repair without new evidence;
- liquidity-vacuum/spread-mean-reversion continuation without a new proof;
- generic semantic/heuristic family expansion;
- any route that treats blocked rows as latent alpha.

A blocked row is not an edge. Missing identity, missing provenance, stale quotes,
wide spreads, missing fill replay, or negative paper LCB are blockers, not
monetization evidence.

## Future hypothesis rule

A future project may reuse this repository as a base only if it starts from a
new pre-registered hypothesis with a bounded proof/disproof plan. Minimum bar:

1. name the exogenous source of market error;
2. collect point-in-time evidence without live trading;
3. require executable CLOB quotes, fees, spread, slippage, min-size, freshness,
   and capacity evidence;
4. require at least 5 usable candidates;
5. require positive after-cost EV and non-negative paper PnL LCB;
6. kill the hypothesis if the bounded window fails.

Until then, keep runtime closed:

- `AI_SCREENER_LIVE_ENABLED=false`
- `AI_SCREENER_KILL_SWITCH=true`
- `AI_SCREENER_EXECUTOR_DRY_RUN=true`
- no funded credentials in active runtime
- no submit/order/cancel/approve/transfer path
