# Monetization Proof Chain and Post-Proof Roadmap

> **For Hermes:** Follow this plan as the canonical sequence after PR #26. Use strict TDD for code slices, bounded diff-only review for risk/evidence changes, and OpenClaw PR workflow. Do not enable live/paper execution in this plan; canary/live work requires a later explicit approval PR.

**Goal:** Move `ai-screener` from advisory diagnostics to evidence-backed monetization readiness without mistaking scanner activity, shadow calibration, or one-window markouts for tradable profit.

**Architecture:** Build a fail-closed proof chain where every candidate must pass explicit evidence gates: stable runtime observe, strict probability/fair-value provenance, after-cost EV, out-of-sample stability, fill/capacity realism, paper-only shortlist, and only then a separate tiny-canary package. After the proof chain is working for one narrow segment, expand into broader systematic exploitation tracks while preserving the same gates.

**Tech Stack:** Python, existing observe artifacts, `scripts/analyze_money_readiness_snapshot.py`, `src/run_cycle.py`, `src/reporting/*`, `src/forecast/*`, `src/signals/*`, pytest, `./scripts/audit_gates.sh`, GitHub Actions.

---

## Current state after PR #26

PR #26 merged the single-venue economics/governance funnel, Alpha Map diagnostics, broad same-venue reprobe diagnostics, forecast-scorecard repair artifact, and advisory shadow-calibrated candidate summaries.

Current interpretation:

- Infrastructure/diagnostics readiness: high.
- Capital readiness: blocked.
- Latest completed canary evidence still showed `0/15` accepted forecast scorecard segments.
- Shadow calibration candidates are diagnostic only; they do not set `forecast_probability` or authorize execution.
- Strict forecast scorecard acceptance and fair-value provenance remain the main monetization blockers.

## Non-negotiable safety contract

Every slice in this plan must preserve:

- `paper_execution_authorized=false` unless a later explicit paper/canary PR changes it.
- `live_execution_authorized=false` unless a later explicit live PR changes it.
- `advisory_only=true` / `compare_only=true` / `not_for_runtime_policy=true` for diagnostics.
- No live submit/cancel/replace/signer/order-path edits in proof-chain slices.
- No probability inference from `confidence`, `score`, or vibes.
- No threshold relaxation to make green numbers appear.
- Missing evidence is a blocker, not zero cost / zero risk / free edge.

---

## Premortem

**Frame:** Six months from now this monetization roadmap failed.

**Most likely failure:** We kept adding smarter reports downstream while the upstream proof chain still produced zero accepted probability/FV rows. The dashboard became impressive, but no candidate had complete probability, cost, freshness, fill, and stability evidence.

**Most dangerous failure:** We wanted monetization so badly that we weakened strict scorecard/FV/provenance gates or treated shadow-calibrated diagnostics as executable probability. That would manufacture positive EV and expose capital to noise, spread, fees, and adverse selection.

**Hidden assumption:** There is at least one narrow Polymarket/Hyperliquid/same-venue segment with repeatable edge after costs and executable depth. This is unproven. A valid outcome is discovering that current alpha classes are not profitable.

**Plan changes from premortem:**

- Put runtime/canary stability repair before any economic claims.
- Make strict-FV/probability provenance the first monetization gate, not an optional downstream field.
- Add after-cost EV only after trusted probability exists.
- Require out-of-sample/window stability and fill/capacity realism before paper shortlist.
- Split post-proof expansion from canary/live work so broad discovery cannot smuggle in execution authorization.

**Pre-execution checklist for every slice:**

- [ ] TDD first for new behavior.
- [ ] Verify no live/signer/order-submit files are touched.
- [ ] Run targeted tests and relevant full gates.
- [ ] Run bounded independent review on evidence/safety boundaries.
- [ ] Report plan compliance % and current blocker movement.

---

## Phase A — Immediate monetization proof chain

### A0. Runtime observe/canary completion reliability

**Objective:** Make fresh observe/canary runs reliably complete and produce artifacts before trusting new monetization evidence.

**Why first:** PR #26's final summary-only canary attempts timed out. We should not build monetization claims on a runtime path that cannot reliably complete fresh verification.

**Likely files:**

- Inspect: `src/run_cycle.py`
- Inspect/modify: observe runner scripts under `deploy/` or `scripts/`
- Tests: existing run-cycle / deploy smoke tests, plus targeted timeout/summary tests if a bug is found

**Acceptance:**

- A bounded local observe/canary run completes without timeout.
- Completion artifact/log is present.
- Safety counters remain zero: no live submit attempts, no executions submitted.
- If external API stalls are the cause, add timeout/error diagnostics rather than hiding them.

**Slice status:** Implemented in PR #28 branch.

- `deploy/scripts/live-canary-smoke.sh` now wraps `src.run_cycle` in a configurable `AI_SCREENER_CANARY_SMOKE_TIMEOUT_SECONDS` fail-closed timeout.
- Timeout exits `124` with explicit safety-unknown diagnostics instead of letting the outer operator/session hang silently.
- Smoke validation no longer requires stale allowlist-only keys that current `run_cycle` output no longer emits; core execution/safety counters remain required.
- Verified bounded dry-run smoke cycle `1778874271` completed and wrote `cycle-1778874271.json`; live submit attempts/executions submitted stayed `0`.

### A1. Strict-FV calibration review artifact

**Objective:** Convert shadow-calibrated candidates into a fail-closed review artifact that answers: “which candidates could become strict FV/probability rows if calibrated evidence passed?”

**Likely files:**

- `src/reporting/forecast_scorecard_repair.py`
- `src/run_cycle.py`
- `scripts/analyze_money_readiness_snapshot.py`
- Tests in `tests/reporting/`, `tests/test_run_cycle.py`, `tests/scripts/`

**Acceptance:**

- Emits `strict_fv_calibration_review` or equivalent advisory artifact.
- Counts candidates by blocker: missing accepted scorecard, insufficient OOS evidence, missing market baseline improvement, missing FV provenance, net-PnL gap.
- No candidate sets `forecast_probability` unless strict accepted evidence already exists.
- No runtime policy changes.

**Slice status:** Implemented in PR #28 branch.

- `forecast-scorecard-repair-cycle-*.json` now includes `strict_fv_calibration_review` as an advisory-only/not-runtime nested review block.
- The review counts candidate rows by strict-FV blocker: missing accepted scorecard, insufficient OOS evidence, missing market-baseline improvement, missing FV provenance, and net-PnL gap.
- Shadow-calibrated candidates are counted separately, including shadow-accepted diagnostics, but `strict_fv_ready_count` remains `0` for rejected repair rows.
- Snapshot and run-cycle summaries surface compact blocker/count fields while forcing paper/live authorization false, even if malformed source artifacts claim true.

### A2. Hardened after-cost EV diagnostics

**Objective:** Compute EV only where trusted probability/FV exists; otherwise emit explicit missing-probability blockers.

**Likely files:**

- `src/validation/expected_value.py`
- `src/reporting/*`
- `scripts/analyze_money_readiness_snapshot.py`
- Tests in `tests/validation/`, `tests/reporting/`, `tests/scripts/`

**Acceptance:**

- Includes fee, spread/slippage, adverse-selection allowance, and total cost.
- Emits break-even probability, probability margin bps, net EV bps/per-share, positive-after-cost flag.
- Missing probability remains unavailable; no confidence/score fallback.
- Aggregates by narrow segment/family for focused review.

**Slice status:** Implemented in PR #28 branch.

- Broad same-venue reprobe rows now require explicit finite `slippage_bps` and `adverse_selection_bps` in addition to strict FV/probability, fees, fresh top-of-book, and fill capacity before after-cost EV is available.
- Rows now surface `spread_cost_bps`, `total_probability_cost_bps`, `break_even_probability`, `probability_margin_bps`, and `net_ev_per_share`; missing cost allowances fail closed with named blockers.
- `after_cost_segment_rollups` aggregates available rows by family/side and snapshot summaries force paper/live authorization false, even if malformed source artifacts claim true.

### A3. Forecast-policy PnL counterfactuals

**Objective:** Determine whether current forecast gates are filtering profitable candidates or correctly blocking harmful/noisy ones.

**Likely files:**

- `src/run_cycle.py`
- `src/reporting/shadow_pnl_artifacts.py` or related reporting module
- Tests for no zero-fill and pending-outcome handling

**Acceptance:**

- Compare policies such as `current_policy`, `no_forecast_gate`, `family_only_forecast_gate`, `hybrid_forecast`.
- Resolved PnL is computed only from resolved outcome rows.
- Pending markouts are reported separately, not converted to zero PnL.
- Output remains advisory-only / not-for-runtime-policy.

**Slice status:** Implemented in PR #28 branch.

- Cycle artifacts now include advisory `forecast_policy_pnl_counterfactual_*` summaries for current policy, no-forecast-gate, family-only forecast gate, market-prior-only, and hybrid-forecast policy views.
- Policy membership metadata is derived from candidate evidence and shadow observations; rows blocked by non-forecast governance/validation reasons are not recovered into relaxed forecast-policy PnL.
- Snapshot analysis surfaces the counterfactual summary while preserving `advisory_only=true` and `not_for_runtime_policy=true`.
- No runtime validation, policy promotion, paper execution, live execution, signer, submit, cancel, or replace path consumes these fields.

### A4. Out-of-sample/window stability

**Objective:** Prevent one good window from being treated as durable edge.

**Likely files:**

- New/modify reporting module under `src/reporting/`
- Analyzer integration in `scripts/analyze_money_readiness_snapshot.py`
- Tests in `tests/reporting/` and `tests/scripts/`

**Acceptance:**

- Uses repeated windows/cycles for the same segment and horizon.
- Labels: `stable_positive`, `insufficient_window_evidence`, `negative_or_decaying`.
- Requires documented minimum material windows and no decaying positive sequence.
- Missing windows are pending/unavailable, not zero evidence.

**Slice status:** Implemented in PR #28 branch.

- Added advisory `oos_window_stability` diagnostics grouped by segment/horizon over repeated material windows.
- Labels are `stable_positive`, `insufficient_window_evidence`, and `negative_or_decaying`; missing/pending windows are counted, not converted to zero.
- Stable-positive requires the configured minimum material windows and no negative/decaying sequence.
- Snapshot analysis surfaces OOS/window stability with forced false paper/live authorization.

### A5. Fill-realism and capacity diagnostics

**Objective:** Prove that a positive paper/EV segment is executable at intended size without consuming the edge.

**Likely files:**

- `src/reporting/broad_same_venue_reprobe.py`
- `src/run_cycle.py`
- Analyzer/reporting tests

**Acceptance:**

- Tracks requested notional, executable notional, capacity/depth notional, spread bps, fill ratio, depth utilization.
- Labels: `capacity_supported`, `capacity_constrained`, `missing_fill_capacity_inputs`.
- Blocks wide-spread/thin-book/high-depth-utilization rows.
- Still no live/paper authorization.

**Slice status:** Implemented in PR #28 branch.

- Reprobe artifacts now include advisory fill-realism/capacity diagnostics per candidate:
  `requested_notional`, `executable_notional`, `capacity_depth_notional`, `fill_ratio`, `depth_utilization`,
  `fill_realism_label`, and `fill_realism_blockers`.
- Labels are strict: `capacity_supported`, `capacity_constrained`, or `missing_fill_capacity_inputs`.
- Runtime and snapshot summaries surface aggregate counts while keeping every field advisory-only / not-for-runtime-policy.
- Missing requested notional, book-side capacity, or spread prevents capacity support rather than assuming readiness.

### A6. Paper-only monetization shortlist package

**Objective:** Produce max 1-3 human-review candidates with complete evidence, still without live execution.

**Likely files:**

- `scripts/analyze_money_readiness_snapshot.py`
- `src/reporting/*`
- Docs/runbook update

**Acceptance:**

- Max 3 candidates.
- Every candidate has strict probability/FV, after-cost EV, OOS stability, fill/capacity proof, and blocker-free evidence lineage.
- Includes explicit “why not live yet” section.
- `paper_execution_authorized=false` until user approves a separate package.

**Premortem adjustment:** A6 fails if the package trusts earlier paper-shortlist shape alone. The package therefore rechecks
strict FV/probability, positive after-cost EV, OOS stability, fill/capacity proof, and lineage before listing a candidate.

**Slice status:** Implemented in PR #28 branch.

- Snapshot analysis now emits `paper_only_monetization_shortlist_package` as a max-3 human-review package.
- Candidates are included only after A1-A5 proof-chain gates are complete for that row/family.
- The package includes an explicit `why_not_live` list and forces paper/live authorization false at package and row level.
- Incomplete lineage, missing strict FV/probability, missing positive after-cost EV, missing OOS stability, or missing fill/capacity proof become blockers.

---

## Phase B — Separate tiny-canary package after proof chain

This phase must be a separate PR and requires explicit user approval.

### B1. Dry-run readiness closure

**Objective:** Close engineering blockers without enabling live submit.

Acceptance:

- Capability probes pass.
- Kill switch remains on by default.
- Executor remains dry-run.
- Operational runbook and rollback are documented.

**Premortem adjustment:** B1 fails if it reuses live-canary preflight semantics that require kill-switch-off/live-enabled settings before the proof package exists. B1 therefore has a separate dry-run readiness package that requires `AI_SCREENER_LIVE_ENABLED=false`, `AI_SCREENER_KILL_SWITCH=true`, and `AI_SCREENER_EXECUTOR_DRY_RUN=true`.

**Slice status:** Implemented in separate PR branch.

- Added `scripts/build_tiny_canary_dryrun_readiness.py` to emit a fail-closed B1 readiness JSON package.
- The package checks capability probe readiness, safe dry-run defaults, and runbook availability without touching credentials or submit paths.
- Added `docs/runbooks/tiny-canary-dry-run-readiness.md` with safety defaults, readiness command, evidence capture, and rollback.
- Existing live-canary smoke/preflight gates are intentionally not relaxed in B1; dry-run smoke remains a later explicitly approved canary-package concern.
- All B1 package outputs force paper/live authorization false and remain advisory/not-runtime-policy.

### B2. Tiny live-canary preparation

**Objective:** Prepare the smallest possible live test, not “load the bankroll.”

Acceptance gates before any real order:

- At least one narrow segment passes A1-A6.
- Mean net paper PnL > 0.
- Median net paper PnL >= 0.
- Lower confidence bound >= 0 under documented method.
- Drawdown proxy within cap.
- Capacity p10 notional >= intended order size.
- Live-vs-shadow divergence telemetry ready.
- Explicit user approval recorded.

**Premortem adjustment:** B2 fails dangerously if a prep manifest is mistaken for live-submit authorization, or if it selects a candidate using only shortlist presence rather than paper PnL/capacity/divergence gates. B2 therefore emits an operator-review-only manifest with `ready_for_live_submit=false`, forces paper/live authorization false, caps selection at one candidate, and blocks on missing approval/B1/A1-A6/economic gates.

**Slice status:** Implemented in separate stacked PR branch.

- Added `scripts/build_tiny_live_canary_prep.py` to build a no-submit tiny-canary prep manifest.
- Added `docs/runbooks/tiny-live-canary-prep.md` with required inputs, candidate gates, hard stops, and non-goals.
- Candidate prep requires A1-A6 package readiness, B1 readiness, explicit approval marker, positive paper PnL, nonnegative median/LCB, bounded drawdown, capacity p10 >= intended size, and divergence telemetry.
- The prep package remains advisory-only/not-runtime-policy and never authorizes paper/live execution.

Canary shape:

- One family/segment.
- One order or tiny bounded notional.
- Hard stop conditions.
- Auto-disable on divergence, stale evidence, or unexpected submit count.

---

## Phase C — Wider plan after monetization proof chain works

Once one narrow segment passes the proof chain, do **not** immediately scale capital. Scale evidence first.

### C1. Segment replication

Goal: prove the edge is not a one-off.

Actions:

- Test adjacent families/markets with the same proof chain.
- Keep per-family scorecards.
- Track degradation when capacity increases.
- Maintain holdout windows.

### C2. Universe expansion with completeness manifests

Goal: broaden discovery without selection bias.

Actions:

- Persist discovered/probed/skipped/failed/unprobed manifests.
- Use stable identities: condition id + token ids, not only slug/id.
- Treat cursor/API/schema failures as `universe_complete=false` blockers.

### C3. Official-source staleness adapters

Goal: add public-source event updates where source-to-rule mapping is strict.

Initial adapters:

- crypto oracle/spot/mark feeds;
- GitHub/releases/blog/RSS/app metadata for launch markets;
- NOAA/NHC/weather skeletons;
- macro/Kalshi watchlists only after rules/API/fees are verified.

### C4. Portfolio/risk allocation layer

Goal: move from single-candidate canary to bounded portfolio candidates.

Requirements:

- per-family caps;
- correlation grouping;
- daily stop and drawdown stop;
- liquidity/capacity-aware sizing;
- regime state: `ok|monitor|halt`;
- no allocation without proof-chain evidence.

### C5. Live execution hardening

Goal: only after proven canaries, build production-grade execution.

Requirements:

- signer/auth isolation;
- reconciliation;
- retry and idempotency controls;
- cancel/replace policy;
- audit logs;
- incident runbook;
- deployment rollback.

### C6. Monetization operating loop

Goal: keep the system honest while running.

Daily/weekly loop:

- collect observe/canary data;
- compute realized vs shadow divergence;
- update segment scorecards;
- kill negative-edge segments;
- promote only with evidence;
- never promote from same-cycle optimism.

---

## Global success metrics

### Proof-chain readiness

Target before paper review:

- fresh observe/canary run completes reliably;
- accepted strict FV/probability rows > 0;
- after-cost EV available > 0;
- positive-after-cost candidates > 0;
- OOS stability rows available;
- fill/capacity diagnostics available;
- max 1-3 paper shortlist candidates.

### Canary readiness

Target before tiny live canary:

- stable positive segment over repeated windows;
- conservative lower-bound net PnL non-negative;
- capacity supports intended tiny size;
- live-readiness blockers closed in separate PR;
- explicit user approval.

### Anti-metrics

Never treat these as monetization proof:

- high scanned/proposed count;
- nonzero candidate count;
- shadow calibration candidate count;
- gross spread before costs;
- confidence/score without calibrated probability;
- fallback fee EV;
- stale quote edge;
- one strong window;
- missing blockers because fields were absent.

---

## Immediate execution order

1. **A0:** diagnose and fix observe/canary completion timeout.
2. **A1:** implement strict-FV calibration review artifact.
3. **A2:** implement hardened after-cost EV diagnostics.
4. **A3:** implement forecast-policy PnL counterfactuals.
5. **A4:** implement OOS/window stability diagnostics.
6. **A5:** implement fill/capacity realism diagnostics.
7. **A6:** generate paper-only monetization shortlist.
8. **B:** only after A passes, create separate tiny-canary package.
9. **C:** only after canary evidence is positive, expand universe/portfolio/execution.

## Current plan compliance baseline

- PR #26 diagnostic/funnel foundation: **complete**.
- New monetization proof-chain plan: **created**.
- Overall monetization readiness: **diagnostic-ready, capital-blocked**.
