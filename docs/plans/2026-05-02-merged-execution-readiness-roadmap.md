# Merged execution-readiness roadmap

Date: 2026-05-02
Existing plan: `docs/plans/2026-05-02-execution-evidence-hardening-plan.md`
Existing PR: `https://github.com/max-chad/ai-screener/pull/20`
New review extract: `docs/reviews/2026-05-02-polymarket-execution-readiness-audit-extract.md`

## Goal

Merge the scoped PR #20 evidence-hardening plan with the broader uploaded execution-readiness audit into one safer roadmap. The merged roadmap keeps the best property of the existing plan — small, reviewable, fail-closed slices — while adding the stronger API/schema, market-quality, fee, execution, and out-of-sample requirements from the new audit.

The north star remains unchanged: do **not** enable live trading until the system proves executable, cost-adjusted, out-of-sample edge and the CLOB V2 execution stack is validated under strict risk controls.

## Short verdict

PR #20 closes a useful first foundation slice, but it should not be treated as complete monetization readiness. It fixes or scaffolds several evidence problems from the first plan:

- cost/fill-aware shadow diagnostics are added beside legacy advisory markouts;
- `book_only` now gates trade/market-info dependent families;
- token/outcome rows and token-scoped IDs reduce YES/NO mixing;
- Gamma keyset pagination support reduces offset discovery drift.

The new DOCX audit adds important blockers that the existing plan did not cover or only covered partially:

- CLOB read API schema correctness: `/midpoint` should read `mid_price`; `/price` side should be normalized to `BUY`/`SELL`;
- one-sided books must not produce fake midpoint/spread=0 tradability;
- official CLOB market fields and fee semantics must be parsed (`mos`, `mts`, `mbf`, `tbf`, `fd`, `feesEnabled`, etc.);
- `_safe_call` should not silently convert API/schema failures into normal zero/default data;
- promotion must eventually depend on net EV, fillability, confidence intervals, capacity, and OOS proof, not raw rule score;
- live execution requires a separate CLOB V2 migration and order-lifecycle reconciliation slice before any canary.

## What to preserve from each plan

### Preserve from the existing PR #20 plan

1. **Fail-closed sequencing.** The first PR deliberately avoids live execution, signer/auth changes, and runtime policy changes. Keep that discipline.
2. **Stacked commits by concern.** Each slice has targeted tests, full gates, and independent review. Continue this rather than making one giant rewrite.
3. **Evidence-first framing.** New fields are diagnostics until observe artifacts prove they are useful. Avoid declaring alpha from advisory fields.
4. **Compatibility-first ingestion changes.** Keyset was added with fallback compatibility; future API/schema fixes should follow the same pattern where safe.
5. **Token/outcome identity hardening.** The review-driven fixes to scope hypotheses and monitor rows by token/outcome are valuable and should be treated as the new baseline.

### Preserve from the new DOCX audit

1. **Concrete API/schema correctness.** Fix `mid_price`, side casing, tradability metadata, official abbreviated CLOB fields, and schema-miss telemetry.
2. **Executable market-quality gates.** Two-sided book validity, quote age, depth/capacity, min order, and stale/error flags must be first-class.
3. **True fill simulation.** The PR #20 shadow slice is a step forward, but the target is orderbook-walk with fill ratio, average fill price, capacity, fees, and quote age.
4. **Family suppression until clean evidence.** Broad harmful families should not keep producing promoted/monitored candidates just because the old score is high.
5. **Out-of-sample proof.** At least one segment needs positive net PnL after costs with CI/drawdown/capacity before any live canary.
6. **CLOB V2 as live-readiness blocker.** Execution stack migration must be separate, tested, and fail-closed before live.
7. **Product fallback path.** Even if automated alpha is not proven, a human-in-the-loop alert/dashboard product can be valuable if the data-quality and explanation layers are honest.

## Coverage matrix

| Theme | Existing PR #20 coverage | New DOCX coverage | Merged response |
| --- | --- | --- | --- |
| Observe-only/live safety | Explicit non-goal, no live changes | Confirms live disabled and says that is correct | Keep live disabled until roadmap exit gates pass |
| Soft shadow economics | Adds executable ask/bid, fees/slippage/capacity telemetry beside legacy fields | Requires full orderbook-walk simulator, quote age, min order, fill ratio | Treat PR #20 as Phase 0. Add full fill simulator/replay in next P0 slice |
| `book_only` degradation | Gates trade-dependent families and emits blocked telemetry | Adds one-sided book false spread/midpoint and data-quality concerns | Add executable quote validity/two-sided book flags and fail-closed signal gating |
| Token/outcome model | Adds outcome rows, token-scoped IDs, monitor metadata | Requires `token_id → outcome → Gamma price` mapping and no fallback to index 0 | Keep PR #20 scaffold; add explicit mapping persistence and missing-map invalidation |
| Discovery pagination | Adds Gamma keyset support and telemetry | Mentions duplicates/budget exhaustion/persistent universe | Keep keyset; add persistent universe/dedup and coverage metrics later |
| CLOB API correctness | Not addressed except keyset endpoints | `mid_price`, `BUY/SELL`, CLOB fields, fee docs | New immediate P0 API/schema slice |
| Fees | PR #20 emits fee/cost fields but still depends on current fee model | Requires official fee formula and fields | New P0 fee-contract slice with doc fixtures |
| Error handling | Not addressed | `_safe_call` swallows failures into defaults | New P0 data-quality/error typing slice |
| Strategy selection | Deferred threshold redesign | Harmful families should be killed/suppressed; momentum only weak watchlist | Add family suppression and segment scorecards after clean replay |
| OOS proof | Deferred follow-up | Requires CI, OOS split, drawdown/capacity | Add OOS replay/paper evidence phase before any canary |
| Live execution | Non-goal | Requires CLOB V2, order lifecycle, risk manager | Separate CLOB V2 readiness PR, still fail-closed |
| Ops/product | Not central | Parquet, runbook, dashboards/alerts | Defer until data correctness is green; keep as P2/P3 path |

## Unified priority plan

### Phase 0 — already in PR #20: evidence foundation

Status: implemented on the current PR #20 branch, still needs review/merge and post-deploy observe artifacts before it becomes proof.

Delivered slices:

1. Preserve first external audit and scoped evidence-hardening plan.
2. Add cost/fill-aware shadow diagnostics beside legacy advisory markouts.
3. Gate trade/market-info dependent families in `book_only`.
4. Add token/outcome row scaffold and token-scoped IDs for hypotheses and monitors.
5. Add Gamma keyset pagination support and telemetry.

Exit gate:

- local lint/build/test pass;
- no live trading enabled;
- PR remains framed as evidence scaffolding, not profitability proof.

### Phase 1 — immediate P0 data/API correctness: stop false alpha sources

Objective: eliminate silent schema/default-data bugs that can create fake executable edge.

Recommended slices, in order:

1. **CLOB read endpoint contract tests.**
   - `get_midpoint()` reads `mid_price`, falls back to legacy `mid` with schema telemetry.
   - `get_price()` normalizes and validates side as `BUY`/`SELL`.
   - Ingestor calls the endpoint with explicit side semantics.

2. **Tradability metadata preservation.**
   - Preserve `active`, `closed`, `archived`, `enableOrderBook`, `acceptingOrders`, `feesEnabled`, `liquidity`, `volume24hr`, `openInterest`, raw outcomes/prices/token IDs, and explicit token/outcome mapping.
   - Add tests showing non-tradable markets cannot look like normal tradable candidates.

3. **Two-sided executable quote validity.**
   - One-sided book should produce `executable_quote_valid=false`, `two_sided_book=false`, and no fake `spread=0` midpoint.
   - Alpha families that require executable quotes should be blocked when quote validity is false.
   - Monitor/report `one_sided_zero_spread_count`; target after fix is 0 for tradable candidates.

4. **Typed ingest/API error and data-quality flags.**
   - Replace blanket `_safe_call(..., default)` behavior for critical endpoints with typed error records and data-quality degradation.
   - Summary artifacts should include endpoint schema misses, API errors, stale/defaulted fields, and blocked reason counts.

5. **Official market constraints and fee fields.**
   - Parse `mos`, `mts`, `mbf`, `tbf`, `fd`, `oas` and long-form equivalents.
   - Preserve `feeSchedule`/`feesEnabled` where available.
   - Contract-test the official taker-fee semantics: `fee = C × feeRate × p × (1 - p)` with maker/taker behavior represented explicitly.
   - Add fixtures based on Polymarket docs and sample payloads.
   - Keep missing/unknown fees fail-closed for promotion, not silently zero.

6. **Executable parity gating.**
   - `outcome_parity_mispricing` cannot be a trading edge when computed from Gamma `outcome_prices` alone.
   - Parity candidates require CLOB bid/ask quotes for all relevant tokens and must be blocked when any leg lacks an executable quote.

Exit gate:

- no ordinary alpha candidate without valid tradability metadata and two-sided executable quote;
- API schema misses are visible in artifacts;
- old fallback/default paths are tagged as degraded, not normal.

### Phase 2 — full execution-aware replay and paper evidence

Objective: move from advisory shadow metrics to replayable cost-adjusted evidence.

Recommended slices:

1. **Orderbook-walk fill simulator.**
   - Inputs: side, requested notional/size, book levels, min order/tick, fee fields, quote timestamp/age.
   - Outputs: fill ratio, average fill price, executable notional, capacity, fee, spread/slippage bps, quote age, rejection/degradation reason.

2. **Shadow observation rewrite/replay.**
   - Markout only when fill ratio and quote validity meet configured thresholds.
   - Keep legacy markouts labeled as advisory/legacy.
   - Recompute historical rows or write a versioned replay output rather than mutating old observations.

3. **Family suppression on clean data.**
   - Suppress/kill families with negative fill-adjusted segments until new evidence says otherwise.
   - Treat current broad sinks as disabled-by-default until replay proves otherwise: `orderbook_imbalance_reversion`, `spread_dislocation_mean_reversion`, and `liquidity_vacuum_dislocation`.
   - Treat `momentum_exhaustion_reversal` as a watchlist segment only after cost/fill/OOS checks.

4. **Segment scorecards.**
   - Require mean, median, CI/lower bound, drawdown, capacity, hit rate after costs, quote-age buckets, and sample size.
   - Distinguish candidate discovery quality from execution profitability.

Exit gate:

- at least one narrow segment has positive net PnL after costs out-of-sample with non-trivial capacity and acceptable drawdown;
- harmful families are suppressed by policy or configured as monitor-only;
- no promotion is based on raw score alone.

### Phase 3 — forecast/EV governance

Objective: ensure “high score” cannot masquerade as positive EV.

Recommended slices:

1. Add `net_ev_after_costs` and CI-aware promotion gates.
2. Add time-split OOS evaluation and leakage checks.
3. Add forecast-quality metrics: Brier, log loss, calibration curve, segment CI.
4. Integrate semantic/resolution ambiguity as veto/sizing constraints, not standalone alpha.
5. Add persistent market universe and dedup/coverage accounting.
6. Add reproducible offline fixtures and CI/contract tests so local and CI runs do not depend on live `py_clob_client`/environment availability.

Exit gate:

- promotion requires positive cost-adjusted EV, acceptable uncertainty, and valid market/rules/resolution risk;
- score remains an input, not the decision itself.

### Phase 4 — CLOB V2 execution readiness, still fail-closed

Objective: prepare execution without allowing accidental real trading.

Recommended slices:

1. CLOB V2 SDK/client migration spike behind interface boundaries.
2. Dry-run order construction fixtures for GTC/GTD/FOK/FAK.
3. Tick/min-order/fee preflight before submit.
4. Cancel/replace and order lifecycle reconciliation.
5. Risk manager: per-market, per-event, daily loss, inventory, and resolution ambiguity limits.
6. Kill switch and no-secret-in-config contract tests.

Exit gate before live canary:

- dry-run submit/reconcile tests pass against V2 semantics;
- runtime capability probe is green;
- risk manager blocks unsafe exposure;
- a proven Phase 2/3 segment exists;
- live canary notional is explicitly tiny and allowlisted.

### Phase 5 — product/ops and research ergonomics

Objective: make the system useful even if automated trading remains unproven.

Recommended slices:

1. Human-in-the-loop alert feed showing liquidity, cost, fillability, risk, and why the signal exists.
2. Parquet/compaction for large journal/artifact analysis.
3. Operator runbook and root README.
4. Dashboard for data-quality, segment scorecards, stale/API errors, and realized-vs-expected paper PnL.

Exit gate:

- alerts never imply guaranteed alpha;
- every alert has execution/risk explanation and data-quality status.

## Recommended next execution order

Do not jump directly to CLOB V2/live. The next best code PR after PR #20 should be:

1. `mid_price` + `BUY/SELL` endpoint contract tests and fix.
2. One-sided book executable-quote validity and fail-closed gating.
3. Market metadata + official constraint/fee field preservation.
4. Typed API/schema error telemetry instead of silent defaults.
5. CLOB-only executable parity gate.
6. Full orderbook-walk fill simulator.
7. Replay/segment scorecard pass on historical observe data.
8. Reproducible offline fixtures/CI contract hardening.
9. Only then CLOB V2 execution-readiness work.

This order closes the biggest false-alpha risks first and keeps live trading disabled while evidence quality improves.

## Validation commands for each implementation PR

Use OpenClaw registered gates plus targeted tests for touched areas:

```bash
./scripts/lint.sh
./scripts/test.sh
./scripts/build.sh
git diff --check
```

For docs-only updates, at minimum run `git diff --check` and the repo gates before pushing.

## Non-goals until exit gates pass

- No automatic live trading.
- No signer/private-key changes in the evidence PR.
- No treating advisory or legacy shadow markouts as proof.
- No promotion from raw score without fill/cost/OOS evidence.
- No hidden zero/default data after endpoint failures.

## Decision

Keep PR #20 as the first foundation PR, but add this merged roadmap so future work does not stop at the narrower first plan. The strongest combined path is:

```text
PR #20 evidence foundation
→ API/schema + executable quote correctness
→ true fill-adjusted replay
→ OOS segment proof and family suppression
→ CLOB V2 fail-closed execution readiness
→ tiny live canary only for one proven segment
```
