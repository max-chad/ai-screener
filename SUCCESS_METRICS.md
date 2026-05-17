# Success Metrics

## Metric hierarchy

The project should be judged in layers. Lower layers are necessary but not sufficient for monetization.

## Layer 1 — Observe/process health

These metrics show the system is alive, not that it is profitable.

Current baseline from cycle `1778790036`:

- candidates scanned: `1109`
- candidates proposed: `1109`
- candidates rejected: `1109`
- Polymarket book probe attempts: `706`
- usable Polymarket bundles: `546`
- usable bundle rate: approximately `77.3%`
- live submit attempts: `0`
- executions submitted: `0`

Targets:

- observe cycles complete without writer-lock overlap or stale-lock ambiguity;
- endpoint error totals remain bounded and visible;
- fresh artifacts include completion markers and lineage;
- safety counters remain zero in observe/paper mode.

## Layer 2 — Evidence-chain availability

These metrics indicate whether edge can even be evaluated.

Current baseline:

- cross-venue candidate pairs: `2184`
- post-prefilter pairs: `40`
- exact pairs: `0`
- probability available: `0`
- fee-ready cross-venue rows: `0`
- quote freshness ready: `false`
- fill-qualified replay rows: `0`
- EV-available rows: `0`

Near-term targets:

- `exact_pair_count > 0`
- `hyperliquid_probability.available_count > 0`
- `fee_provenance_ready=true` on rows with valid fee source/timestamp
- `quote_book_freshness_ready=true` for a meaningful subset of executable books
- `execution_replay_fill_qualified_count > 0`
- `ev_available_count > 0`

## Layer 3 — Edge quality

These metrics indicate whether there may be a real edge.

Targets before paper monetization review:

- `positive_after_cost_count > 0`
- positive rows have:
  - exact settlement equivalence;
  - known side polarity;
  - trusted probability provenance;
  - verified fee model;
  - adverse-selection/capacity assumptions;
  - executable freshness;
  - fill-qualified replay.
- no positive row depends on fallback fees, stale books, missing probability, or non-exact equivalence.

## Layer 4 — Paper PnL and stability

Targets before any tiny canary discussion:

- repeated paper observations by segment/family;
- positive mean net paper PnL after fees/spread/slippage/adverse-selection;
- median net paper PnL non-negative;
- lower confidence bound non-negative under documented method;
- drawdown proxy within cap;
- capacity p10 notional >= intended tiny order size;
- stability across multiple windows and regimes;
- no single-window outlier dominates the conclusion.

## Layer 5 — Canary readiness

Targets before separate canary PR:

- at least one segment has `positive_watch` or stronger paper-only status over repeated windows;
- live readiness blockers are explicitly closed in a separate package;
- kill switch defaults on;
- live submit cap tiny and explicit;
- stop conditions documented;
- live-vs-shadow divergence telemetry ready;
- user approval recorded separately.

## Anti-metrics

These should never be treated as proof of monetization:

- high scanned/proposed candidate count;
- nonzero book probe count;
- gross spread before exactness/probability/fees/freshness;
- confidence/score without calibrated probability;
- fallback fee EV;
- stale quote/book edge;
- same-cycle labels masquerading as future outcomes;
- absence of blockers caused by missing artifact fields.

## Current monetization readiness estimate

As of PR #26 merge and latest reviewed artifacts:

- observe/process health: moderate/good, but fresh canary completion timeout needs repair;
- evidence-chain honesty: good and improving;
- diagnostic/funnel infrastructure: high;
- paper monetization readiness: low / blocked by strict FV-probability and after-cost evidence;
- live monetization readiness: blocked.

The next success milestone is not profit. It is the first nonzero, auditable path through:

`strict FV/probability provenance -> after-cost EV -> OOS stability -> fill/capacity realism -> paper-only shortlist`.

The wider proof-chain roadmap remains `docs/plans/2026-05-15-monetization-proof-chain-and-post-proof-roadmap.md`; the immediate post-PR #28 action plan, including local/self-hosted CI replacement while GitHub Actions minutes are constrained, is `docs/plans/2026-05-16-monetization-action-plan-and-local-ci.md`.
