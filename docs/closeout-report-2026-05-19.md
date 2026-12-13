# ai-screener closeout report — research base

Date: 2026-05-19

## Executive verdict

**CLOSE the current alpha hypothesis.** Preserve the repository as a research
base and reusable safety/infrastructure prototype for a future, separate
hypothesis.

Confidence: **high**.

This is not a claim that the engineering was wasted. The useful result is that
the system became strict enough to stop a non-profitable strategy from being
mistaken for a money-printing machine.

## Final machine-readable state

The final bounded proof/disproof path reports:

- `money_printing_ready=false`
- `readiness_percent=0`
- `final_bounded_proof_disproof_attempted=true`
- `project_closeout_review_recommended=true`
- `recommended_operator_decision=close_or_radically_pivot_project_before_more_engineering`
- `usable_source_candidate_row_count=0`
- `alpha_map_positive_edge_candidate_count=0`
- `paper_candidate_pool_additions_ready_count=0`
- `candidate_shortfall_after_generation=5`

Triggered kill criteria:

- `zero_usable_candidate_rows_after_final_family_expansion`
- `zero_positive_edge_candidates_after_final_family_expansion`
- `candidate_pool_shortfall_after_final_family_expansion`
- `constraint_graph_lane_falsified`
- `same_venue_strict_fv_lane_falsified`

The current top-level money-printing report remains fail-closed:

- `money_printing_ready=false`
- `readiness_percent=0`
- `paper_execution_authorized=false`
- `live_execution_authorized=false`
- funding/runtime authorization remains false

## Economic evidence

The project did not find a surviving source of edge.

Previously observed paper evidence was not merely incomplete; it was negative:

- latest batch mean paper PnL: `-0.05179291`
- latest batch median paper PnL: `-0.02666667`
- latest batch lower confidence bound: `-0.09891846`
- cumulative matched paper sample count: `10`
- cumulative mean paper PnL: `-0.03977888`
- cumulative median paper PnL: `-0.02313725`
- cumulative lower confidence bound: `-0.06584117`
- primary blocker: `paper_pnl_lcb_persistent_negative_across_fresh_samples`

After the bounded proof/disproof sequence, candidate generation reached the
terminal state: zero usable candidates and zero positive after-cost candidates.

## Alpha-family disposition

- Historical paper families: **falsified/quarantined**. Negative paper PnL and
  negative LCB dominate.
- Same-venue strict fair value / spread-dislocation lane: **falsified or
  exhausted for the current evidence set**. It does not produce surviving
  strict-FV, spread, after-cost, paper-ready candidates.
- Constraint graph / resolution-source lane: **falsified or exhausted for the
  current evidence set**. Missing/generic provenance and unavailable fill replay
  cannot be treated as edge evidence.
- Cross-venue fair value / locked-arbitrage lane: **blocked and not promising
  under current implementation**. Exact pair identity and positive after-cost EV
  did not materialize.
- Liquidity-vacuum and spread-mean-reversion lanes: **unproven and not worth
  further work without a new bounded proof**.
- Generic semantic/heuristic alpha-map expansion: **closed for this project**.
  Heuristic family generation is not profitability proof.

## What to preserve

Keep these pieces as reusable research infrastructure:

- fail-closed authorization and hostile-source sanitization;
- observe-only artifact loops;
- CLOB book validation, tick/min-size/fee/freshness checks;
- after-cost EV discipline;
- paper markout and lower-confidence-bound review;
- candidate identity reuse guards;
- family/segment quarantine after negative evidence;
- machine-readable kill criteria and closeout recommendations;
- local/self-hosted gate discipline.

These are useful for the next project because they make it harder for missing
or weak evidence to become execution permission.

## What not to preserve as active work

Do not keep extending the current repair treadmill:

- no further current-hypothesis alpha-family repair slices;
- no paper expansion on the same families;
- no live/canary/funding prep;
- no runtime policy relaxation;
- no treating blocked rows as latent alpha;
- no using tests or readiness fields as a substitute for economic edge.

Passing tests prove the safety/reporting contracts. They do not prove positive
expected value.

## Runtime closeout posture

The project should remain safe even if the repository is reused later:

- cron/scheduled autopilot jobs stopped;
- observe/live timers disabled unless a new approved hypothesis explicitly
  starts an observe-only proof;
- `AI_SCREENER_LIVE_ENABLED=false`;
- `AI_SCREENER_KILL_SWITCH=true`;
- `AI_SCREENER_EXECUTOR_DRY_RUN=true`;
- no funded wallet or submit credentials in active runtime;
- no submit/order/cancel/approve/transfer activity.

## Future reuse rule

A future hypothesis must start as a new pre-registered research package, not as
continuation of this alpha.

Minimum bar before any paper/live discussion:

1. name the external source of market error;
2. collect point-in-time data without live trading;
3. require executable CLOB evidence, not Gamma-only or prose-only evidence;
4. include fees, spread, slippage, min order size, freshness, capacity, and fill
   realism;
5. produce at least 5 usable candidates;
6. produce positive after-cost EV;
7. produce non-negative paper PnL LCB;
8. kill the hypothesis if the bounded proof window fails.

## Final recommendation

Close the current `ai-screener` trading-alpha project. Keep the code as a
research base and guardrail library. Start a future hypothesis only as a new,
bounded proof/disproof with explicit kill criteria.
