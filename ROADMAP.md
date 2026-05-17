# Roadmap

## Current stage

PR #26 merged the single-venue economics/governance funnel, Alpha Map diagnostics, broad same-venue reprobe diagnostics, forecast-scorecard repair artifact, and advisory shadow-calibration candidate summaries.

The canonical post-PR #28 action plan is `docs/plans/2026-05-16-monetization-action-plan-and-local-ci.md`. It supersedes the earlier proof-chain roadmap as the immediate execution plan because it adds the GitHub Actions budget constraint and local/self-hosted validation track.

The current system is observe/paper-only. It can collect candidates and produce diagnostics, but it has not yet proven tradable edge because the monetization proof chain still stops at structural blockers:

- fresh observe/canary completion reliability still needs a stable non-timeout verification run;
- strict forecast scorecard / fair-value probability provenance has not accepted live candidates;
- shadow-calibrated candidates are advisory diagnostics, not executable probabilities;
- no trusted after-cost EV candidate has passed probability, fee/spread/slippage/adverse-selection, freshness, fill/capacity, and OOS-stability gates;
- no paper-only shortlist is ready;
- live/canary execution remains blocked until a separate explicitly approved package.

## Roadmap principles

1. Repair upstream evidence before tuning downstream thresholds.
2. Keep every new diagnostic advisory-only unless a separate live/canary PR explicitly changes that.
3. Measure false positives and false negatives separately.
4. Do not remove a blocker unless it is replaced by a better-scoped proof field.
5. Every phase must produce before/after funnel counts.

## Phase 0 — Baseline and overcaution instrumentation

Goal: make the funnel measurable and expose where strict gates may be suppressing real edge.

Deliverables:

- `edge_funnel` in `scripts/analyze_money_readiness_snapshot.py`
- before/after counts for:
  - scanned candidates;
  - candidate pairs;
  - exact pairs;
  - probability availability;
  - fee-ready rows;
  - freshness readiness;
  - replay total / fill-qualified rows;
  - EV-available rows;
  - positive-after-cost rows.
- advisory counterfactuals such as:
  - `would_pass_if_exactness_parser_repaired`
  - `would_pass_if_probability_provenance_available`
  - `would_pass_if_fee_verified`
  - `would_pass_if_fresh_reprobe_available`

Exit criteria:

- snapshot identifies whether blockers are true economic blockers or likely parser/provenance false negatives;
- no runtime/live behavior changes.

## Phase 1 — Exact-equivalence repair

Goal: move from `exact_pair_count=0` to auditable exact-pair evidence without false equivalence.

Deliverables:

- non-exact reason sample leaderboard for `missing_target_price`, `missing_underlying`, `missing_expiry`, `settlement_source_mismatch`, `side_polarity_*`;
- Polymarket crypto price-binary extraction from narrow title/question/slug patterns;
- side-polarity audit for YES/NO vs up/down/below/above semantics;
- false-positive regressions for ETF AUM / market cap / volume / revenue non-price thresholds.

Exit criteria:

- `missing_target_price` and `missing_underlying` decrease on fresh smoke data;
- any nonzero exact pairs include complete settlement dimensions and side polarity.

## Phase 2 — Probability provenance

Goal: produce trusted compare-only probability rows where inputs are auditable.

Deliverables:

- diagnosis for `invalid_spot_price` and `invalid_annualized_volatility`;
- per-underlying spot/vol/source maps;
- explicit input source counts;
- no fallback across assets;
- `runtime_policy_probability_bridge_enabled=false` remains true.

Exit criteria:

- fixture/smoke can produce `hyperliquid_probability.available_count > 0` only with explicit spot/vol/clock provenance.

## Phase 3 — Fee and cost provenance

Goal: replace `fallback_fee` with verified fee evidence and keep other costs explicit.

Deliverables:

- verified fee source/artifact + ISO timestamp accepted;
- malformed/generic fee source remains blocked;
- adverse-selection and capacity costs are named blockers when absent, not zero defaults.

Exit criteria:

- `fee_provenance_ready=true` possible on valid source/timestamp;
- no free-trading default path.

## Phase 4 — Freshness repair

Goal: separate real stale books from collection-latency/parser artifacts.

Deliverables:

- provider age, decision age, collector latency, timestamp source counts;
- scoped blockers for real provider staleness vs long-cycle delay;
- optional paper-only near-candidate reprobe if latency is the root cause.

Exit criteria:

- `quote_book_freshness_ready` is meaningful and actionable;
- no collector-only timestamp is treated as executable freshness.

## Phase 5 — Fill-qualified replay and after-cost EV

Goal: prove candidates can be paper-filled and evaluated after costs.

Deliverables:

- fill-qualified replay rows for eligible exact/probability/fee/fresh candidates;
- blocked replay rows with specific reasons when evidence is missing;
- after-cost EV aggregation;
- `positive_watch` paper segments only after fill/EV evidence exists.

Exit criteria:

- `execution_replay_fill_qualified_count > 0`;
- `ev_available_count > 0`;
- `positive_after_cost_count > 0` only when all proof fields are present.

## Phase 6 — Stability, regime, and anti-self-deception

Goal: prove any positive segment survives repeated windows and market regimes.

Deliverables:

- OOS/window stability scorecards;
- regime segmentation;
- leaderboard governance;
- holdout/frozen metric controls.

Exit criteria:

- at least one `positive_watch` segment remains positive after costs over repeated windows with uncertainty reported.

## Phase 7 — Separate tiny canary package

Goal: prepare, not execute, a tiny live canary package after paper evidence exists.

Deliverables:

- separate PR;
- explicit user approval gate;
- tiny caps and stop conditions;
- live-vs-shadow divergence telemetry;
- kill switch defaults on.

Exit criteria:

- live/canary authorization exists only in the separate package, never in the evidence PR.
