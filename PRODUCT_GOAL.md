# Product Goal

## One-line goal

Build an evidence-first Polymarket edge discovery system that can find deterministic, repeatable market inefficiencies and prove paper profitability before any live capital is authorized.

## Product thesis

The system should not be a generic trading bot. It should be a monetization evidence factory:

1. discover candidate markets and signals;
2. prove the candidate is semantically/executably tradable;
3. compute trusted probability and after-cost EV;
4. replay realistic paper fills and markouts;
5. rank narrow segments that are stable enough for a later tiny canary;
6. fail closed whenever evidence is missing, stale, ambiguous, or untrusted.

The near-term business target is a small-capital MVP for Polymarket, starting in observe/paper mode and only later moving to tiny live canary when the evidence chain supports it.

## Current factual baseline

Latest reviewed observe cycle: `1778790036`.

Current state from fresh artifacts:

- candidates scanned/proposed/rejected: `1109 / 1109 / 1109`
- cross-venue candidate pairs: `2184`
- exact cross-venue pairs: `0`
- EV-available cross-venue rows: `0`
- positive-after-cost rows: `0`
- Hyperliquid probability available: `0`
- fee provenance: `fallback_fee` on `40/40` cross-venue rows
- quote freshness: not ready; stale provider/book timestamp issues present
- fill-qualified replay rows: `0`
- live submit attempts: `0`
- executions submitted: `0`

Interpretation: collection and diagnostics work; monetizable edge is not yet proven.

## Non-goals

- Do not optimize for high trade count.
- Do not treat scanner activity as profit proof.
- Do not infer probability from confidence/score just to unblock EV.
- Do not turn missing fees, stale books, non-exact pairs, or missing fill evidence into defaults.
- Do not authorize live/canary/deploy from this evidence PR.

## Success definition

The product is working when it can repeatedly produce a small set of paper-only candidate segments where:

- semantic/exact equivalence is proven;
- probability provenance is trusted;
- fee/adverse-selection/capacity costs are explicit;
- quote freshness is executable, not collector-only;
- fill replay is qualified;
- net EV / markout / paper PnL are positive after costs;
- results remain stable across windows and market regimes;
- safety gates still block live until a separate reviewed canary package exists.

## Operating philosophy

Prefer honest zeroes over fake positives. A blocker becoming more specific is progress. A positive EV row without trusted evidence is not progress.
