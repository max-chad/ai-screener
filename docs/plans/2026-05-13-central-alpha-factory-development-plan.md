# Central Alpha Factory Development Plan

> **For Hermes:** This is the canonical central plan for the `ai-screener` Alpha Factory track from 2026-05-13 onward. Use this plan as the denominator for future `% complete` reports. Older plans remain historical/source material; do not treat them as competing active roadmaps.

**Goal:** Build a deterministic, evidence-first system that can discover, falsify, rank, and eventually safely canary-test repeatable after-cost Polymarket/Hyperliquid trading inefficiencies.

**Architecture:** Move in strict stages: consolidate the evidence/reporting baseline, restore clean observe data collection, prove data coverage, prove economics-complete EV, prove opportunity survival, prove OOS repeatability, then only in a later explicit PR run a tiny live canary. Every stage is fail-closed; green tests and dashboards are not live authorization.

**Tech stack:** Python, pytest/ruff/build scripts, JSONL/cycle artifacts, `src/run_cycle.py`, `src/reporting/*`, `src/validation/*`, `src/forecast/*`, observe-only systemd/cron wrappers, GitHub PR workflow.

---

## 0. Canonical status model

### New baseline

This plan starts at **0% execution progress** on 2026-05-13.

Existing PR #24 work is treated as **starting infrastructure**, not as completed percentage inside this new central plan. In future reports, use two numbers:

1. **Central plan progress:** percentage through this document, starting at 0% now.
2. **Current PR/slice completion:** whether the active implementation slice is done, verified, and pushed.

### Current repository state at baseline

Active integration target:

- Repository: `/opt/repos/ai-screener`
- Active PR: https://github.com/max-chad/ai-screener/pull/24
- Branch: `bot/20260509-alpha-factory-data-coverage-foundation`
- Current HEAD at plan creation: `f5b9dd76e80d71344ce2255cee824075b5585e0e`
- PR state at plan creation: open draft, mergeable clean, no remote checks configured

Baseline assets already present in PR #24:

- deterministic observe analytics: `src.reporting.observe_analytics`
- observe storage cleanup utility
- forecast dataset coverage diagnostics
- forecast scorecard rejection reason diagnostics
- forecast repair queue/root-cause/action/experiment diagnostics
- report-only OOS calibration evidence gates
- profitability gate dashboard foundation
- survival-label rollups foundation
- token-efficient development plan

Baseline limitations that remain:

- observe corpus may be pre-diagnostic or missing latest embedded evidence fields;
- many reports are diagnostics, not proof of profitable execution;
- cross-venue exact-equivalence/EV-complete rows still need production-quality evidence;
- OOS repeatability and category-level lower-confidence bounds are not yet sufficient for canary;
- live/canary readiness is intentionally **0%**.

---

## 1. Progress accounting

### Weights by stage

Use these weights for future `% complete` estimates:

- Stage 0 — Plan consolidation and baseline control: **5%**
- Stage 1 — Clean observe loop and data-retention baseline: **10%**
- Stage 2 — Data coverage and exact-equivalence pipeline: **15%**
- Stage 3 — Economics-complete EV and probability evidence: **18%**
- Stage 4 — Opportunity survival / replay / closeout evidence: **17%**
- Stage 5 — OOS repeatability, segment stability, leaderboard: **20%**
- Stage 6 — Tiny canary readiness package, separate approval PR: **15%**

Total: **100%**.

### Iteration definition

One iteration means one safe PR slice:

- compact slice contract;
- RED/focused test first when code changes;
- implementation;
- targeted tests;
- full preflight before commit unless docs-only;
- safety scan/diff inspection;
- commit + push + PR body update;
- final report with central-plan `% complete`.

### Estimated iteration count to complete this plan

Approximate remaining effort: **31-39 implementation iterations**.

Expected midpoint: **35 iterations**.

Breakdown:

- Stage 0: 1-2 iterations
- Stage 1: 3-4 iterations
- Stage 2: 5-7 iterations
- Stage 3: 6-8 iterations
- Stage 4: 5-7 iterations
- Stage 5: 7-9 iterations
- Stage 6: 4-5 iterations

These are implementation/review iterations, not calendar days. Observe-window stages also require wall-clock data collection between code slices.

---

## 2. Global invariants

These apply to every stage.

### Safety invariants

- No live orders unless Stage 6 explicitly creates a separate canary PR and the user approves it.
- Every report-only diagnostic must carry or preserve:
  - `advisory_only=true`
  - `not_for_runtime_policy=true`
  - `live_authorized=false`
  - `canary_authorized=false`
- Missing evidence is a blocker, not zero cost and not `true_no_edge`.
- No readiness label may be derived from stale/future quotes, missing fees, missing capacity, missing probability evidence, malformed artifacts, or incomplete replay rows.
- Green tests are engineering evidence, not trading authorization.

### Development invariants

- One cumulative Alpha Factory PR unless the user asks to split.
- Large safe TDD slices, not many tiny victory commits.
- Deterministic reporting before LLM interpretation of large data.
- Full command bundle before non-doc commits:
  ```bash
  ./scripts/lint.sh && ./scripts/test.sh && ./scripts/build.sh && ./scripts/audit_gates.sh
  ```
- Every final report must include:
  - PR/commit/head;
  - changed files;
  - verification;
  - safety posture;
  - central-plan `% complete`;
  - next best slice.

---

## 3. Stage 0 — Plan consolidation and baseline control

**Weight:** 5%

**Goal:** Stop roadmap drift. Make this document the single active plan and make progress reporting unambiguous.

### Stage 0.1 — Central plan document

**Objective:** Create this plan and explicitly demote older plans to source material.

**Files:**

- Create: `docs/plans/2026-05-13-central-alpha-factory-development-plan.md`
- Optionally later modify: older plan docs with a short pointer to this central plan

**Acceptance:**

- Plan exists in repo.
- Plan states baseline is 0% from 2026-05-13.
- Plan contains stages, substages, progress weights, and iteration estimate.

### Stage 0.2 — Plan index / pointer cleanup

**Objective:** Reduce confusion from many historical plans.

**Actions:**

- Add a short pointer in the most-used historical plans:
  - `2026-05-09-profit-alpha-factory-roadmap.md`
  - `2026-05-12-alpha-factory-token-efficient-development.md`
  - `2026-05-03-multi-venue-profitability-roadmap.md`
- Do not delete historical docs; they are still useful evidence/source material.

**Acceptance:** future agents can identify the central plan without reading all prior plans.

### Stage 0.3 — Baseline status snapshot

**Objective:** Add a deterministic status command/report that prints current central-plan progress and latest evidence blockers.

**Likely files:**

- `src/reporting/observe_analytics.py`
- or a small `src/reporting/alpha_factory_status.py`
- tests under `tests/reporting/`

**Acceptance:** one command can produce compact status: stage, blockers, latest observe evidence, central-plan percentage.

**Estimated iterations:** 1-2.

---

## 4. Stage 1 — Clean observe loop and data-retention baseline

**Weight:** 10%

**Goal:** Ensure new evidence is generated by current code, not stale artifacts, and can be audited later.

### Stage 1.1 — Clean post-plan observe restart

**Objective:** Run observe-only collection from a clean/current artifact shape.

**Acceptance gates:**

- no active stale writers;
- cleanup utility dry-run/apply used safely if needed;
- observe loop starts with live disabled, paper/dry-run, force-block, kill switch;
- first cycle artifact contains current fields:
  - `forecast_scorecard_summary`
  - `forecast_oos_calibration_report`
  - profitability dashboard fields
  - survival rollups where applicable;
- `executions_submitted=0` and `live_submit_attempts_in_cycle=0`.

### Stage 1.2 — Observe health/status watchdog without LLM burn

**Objective:** Use deterministic cron/systemd/no-agent watchdog for observe health.

**Acceptance gates:**

- recurring check does not launch an LLM;
- reports only failures or compact status;
- detects stale lock, dead writer, missing latest artifact, live-submit anomaly.

### Stage 1.3 — Artifact retention and provenance check

**Objective:** Make promoted/evaluated rows replayable.

**Acceptance gates:**

- artifacts retain enough raw/normalized venue/probability/replay evidence for audit;
- missing retention is surfaced as readiness blocker;
- completion markers/checksums are respected by rollups.

**Estimated iterations:** 3-4.

---

## 5. Stage 2 — Data coverage and exact-equivalence pipeline

**Weight:** 15%

**Goal:** Produce non-zero, trustworthy candidate coverage before interpreting EV/profitability.

### Stage 2.1 — Hyperliquid observe correctness and telemetry

**Objective:** Verify HIP-4 API shape, outcome IDs, l2Book coin notation, book timestamps, two-sided-book validation, and degradation reasons.

**Acceptance gates:**

- non-zero normalized Hyperliquid outcome rows in a fresh observe window, or explicit typed blocker;
- malformed/one-sided/crossed/stale books fail closed;
- no `/exchange`, signer, private-key, or live runtime path touched.

### Stage 2.2 — Polymarket candidate/probe quality manifest

**Objective:** Keep broad recall while distinguishing universe cap, prefilter cap, quote shortlist, book probe, and executable evidence.

**Acceptance gates:**

- candidate/probe lifecycle counters are emitted;
- low-quality batch quotes are not executable evidence;
- no market-limit narrowing is mistaken for no edge.

### Stage 2.3 — Exact-equivalence taxonomy

**Objective:** Make `cross_venue_ev_available_count == 0` explainable.

**Required blockers:**

- `no_hyperliquid_rows`
- `no_exact_equivalence`
- `stale_quote`
- `one_sided_book`
- `insufficient_notional`
- `missing_fee`
- `missing_capacity`
- `negative_after_cost_edge`
- `true_no_edge`

**Acceptance gates:**

- at least one fresh observe window with counts for every pipeline step;
- exact-equivalence candidates are strict settlement matches, not title similarity;
- missing evidence never increments EV-complete counts.

### Stage 2.4 — Coverage production-quality gate

**Objective:** Establish enough coverage for later EV/OOS analysis.

**Minimum targets before Stage 3 exit:**

- `>=500` normalized Hyperliquid outcome rows;
- `>=100` exact-equivalence candidates;
- `>=20` EV-complete opportunities;
- `>=3` independent days, or explicit blocker if wall-clock collection is still running.

**Estimated iterations:** 5-7.

---

## 6. Stage 3 — Economics-complete EV and probability evidence

**Weight:** 18%

**Goal:** Count positive EV only when all economic and probability inputs are explicit, current, and replayable.

### Stage 3.1 — Strict fee/source provenance

**Objective:** Replace decorative/fallback cost assumptions with blocking provenance.

**Required fee states:**

- `known_zero_fee`
- `market_fee`
- `category_fee`
- `token_specific_fee`
- `fallback_fee`
- `missing_fee`

**Acceptance gates:**

- `fallback_fee` and `missing_fee` block positive-after-cost readiness;
- fee calculation is price-aware where venue mechanics require it;
- tests cover low-price/high-size notional pitfalls.

### Stage 3.2 — Probability evidence source precedence

**Objective:** Prevent degenerate placeholders from beating trusted advisory forecast probability.

**Acceptance gates:**

- `0.0`/`1.0` placeholders are not treated as explicit trusted probability evidence;
- accepted advisory forecast metadata can provide compare-only probability;
- source precedence is deterministic and reported.

### Stage 3.3 — Full after-cost EV completeness

**Objective:** Positive-after-cost counts require probability, fee, spread/slippage, adverse selection, capacity, and quote freshness.

**Acceptance gates:**

- any missing component sets `economics_evidence_complete=false`;
- blocker counts are emitted by family/category/source;
- positive raw edge with missing economics does not count as positive EV.

### Stage 3.4 — EV governance/report bridge

**Objective:** Surface EV evidence for review without making it runtime policy.

**Acceptance gates:**

- namespaced advisory fields only;
- unsafe/missing scope flags fail closed;
- report markdown and JSON agree;
- no live/canary readiness implication.

**Estimated iterations:** 6-8.

---

## 7. Stage 4 — Opportunity survival / replay / closeout evidence

**Weight:** 17%

**Goal:** Measure where candidates die between raw signal and realized/resolved after-cost outcome.

### Stage 4.1 — Strict execution replay rows

**Objective:** Persist replay evidence fields with strict loaders and skip counters.

**Required evidence classes:**

- quote timestamps and receive timestamps;
- bid/ask levels used;
- intended vs executable notional;
- fee/adverse/capacity sources;
- order identity;
- markout statuses and values;
- closeout/resolution status and PnL.

**Acceptance gates:** malformed, stale, future-dated, pending, non-observed, or counter-mismatched rows cannot become evidence.

### Stage 4.2 — Markout and closeout evidence

**Objective:** Make markout/closeout/resolution PnL usable for survival scoring.

**Required horizons:**

- `5m`
- `15m`
- `30m`
- `1h`
- `2h`
- `4h`
- `24h`

**Acceptance gates:**

- missing/pending/stale horizons are not zero-filled;
- resolved PnL requires strict finite non-bool numerics;
- closeout scorecards fail closed on artifact counter mismatch.

### Stage 4.3 — Survival labels and rollups

**Objective:** Classify every candidate's lifecycle.

**Labels:**

- `raw_only`
- `quote_checked`
- `book_walk_fill_qualified`
- `markout_positive`
- `closeout_positive`
- `oos_eligible`
- `stage6_review_candidate` — advisory only; not canary authorization
- `blocked_missing_evidence`
- `blocked_negative_after_cost`

**Acceptance gates:** reports show counts by family/category/source and blockers explain every loss of candidates.

### Stage 4.4 — Survival dashboard integration

**Objective:** Feed survival results into the profitability gate dashboard.

**Acceptance gates:** dashboard shows raw → quote → book-walk → markout → closeout → OOS funnel; no stage can be skipped by positive raw EV alone.

**Estimated iterations:** 5-7.

---

## 8. Stage 5 — OOS repeatability, segment stability, and leaderboard

**Weight:** 20%

**Goal:** Prove that any candidate edge is repeatable across independent days/markets/regimes and not a one-off global-average artifact.

### Stage 5.1 — Strategy-family contracts

**Objective:** Every candidate family must declare what it is trying to exploit and what evidence it needs.

**Required fields:**

- `family_id`
- `signal_definition`
- `data_requirements`
- `entry_rule`
- `exit_or_markout_rule`
- `cost_model`
- `capacity_model`
- `known_failure_modes`
- `oos_test`
- `promotion_gate`

**Acceptance gates:** no family emits a promotion-review label without a contract.

### Stage 5.2 — Forecast/OOS calibration repair

**Objective:** Turn current forecast repair diagnostics into actual offline calibration experiments.

**Acceptance gates:**

- market-baseline calibration shadow experiment runs offline;
- capped hybrid/probability-delta trials are evaluated OOS;
- Brier/log-loss/after-cost net PnL/support evidence is explicit;
- no threshold/gate relaxation until evidence beats baseline.

### Stage 5.3 — Category and source provenance

**Objective:** Prevent readiness borrowing across unrelated categories or provenance sources.

**Acceptance gates:**

- category/source is trusted metadata, not title guessing;
- category-source mismatches fail closed;
- unknown category is explicit and blocks category-level promotion.

### Stage 5.4 — Segment stability and anti-middle diagnostics

**Objective:** Detect broad global positives that hide unstable category subsegments.

**Metrics:**

- category entropy;
- per-category qualified rows;
- per-category lower-confidence bound;
- segment stability blockers;
- stale/missing-cost rates.

**Acceptance gates:** global positive averages cannot promote if category/source LCB is <= 0 or sparse.

### Stage 5.5 — Alpha leaderboard

**Objective:** Rank by repeatable after-cost evidence, not raw PnL.

**Leaderboard row fields:**

- family/category/source;
- candidate/fill/resolved counts;
- mean/median/LCB net EV/PnL;
- capacity at size;
- stale and missing-cost rates;
- OOS win rate;
- readiness label and blockers.

**Acceptance gates:** one huge positive trade cannot produce readiness; leaderboard labels remain advisory until Stage 6.

### Stage 5.6 — Statistically useful observe window

**Minimum before Stage 6 planning:**

- `cycles >= 100`
- `independent_days >= 3`
- `distinct_markets_per_candidate_family >= 20`
- `ev_complete_candidates >= 100`
- `fill_qualified_replay_rows >= 100`
- category/source LCB positive for selected family
- stale/future quote blockers near zero for promoted rows
- missing economics blockers zero for promoted rows
- artifact retention complete for promoted rows

**Preferred:** 7 days observe-only across multiple market regimes.

**Estimated iterations:** 7-9.

---

## 9. Stage 6 — Tiny canary readiness package, separate approval PR

**Weight:** 15%

**Goal:** Prepare, but not silently enable, a tiny live canary only after Stages 1-5 produce positive evidence.

### Stage 6.1 — Readiness audit package

**Objective:** Generate a human-reviewable package proving why one specific family/category/source is eligible for tiny canary consideration.

**Acceptance gates:**

- full evidence chain from raw signal to OOS after-cost result;
- blocker counts are clean or explicitly accepted by user;
- no missing artifact retention;
- independent review finds no data leakage/readiness shortcut.

### Stage 6.2 — Canary manifest and controls

**Required controls:**

- explicit user approval artifact;
- tiny `max_notional_per_order`;
- `max_orders_per_cycle=1`;
- max daily loss cap;
- allowlist by family/category/market;
- kill switch tested;
- durable pre-submit intent ledger;
- no duplicate retry submission;
- mandatory reconciliation;
- unknown order state blocks new submit.

### Stage 6.3 — Separate canary PR

**Objective:** Keep live-enabling code/reconfiguration out of the evidence PR.

**Acceptance gates:**

- separate PR;
- full gates green;
- safety/runbook updated;
- explicit user approval before merge/deploy;
- canary starts with minimal capital and immediate stop conditions.

### Stage 6.4 — Tiny canary postmortem loop

**Objective:** Compare live canary vs shadow expectation before any scale-up.

**Acceptance gates:**

- live/shadow divergence below threshold;
- reconciliation clean;
- no duplicate/unknown order states;
- no cap breach;
- stop if evidence degrades.

**Estimated iterations:** 4-5, after evidence exists.

---

## 10. Suggested next 10 iterations

These are the immediate execution queue after this plan is committed.

1. **Central status reporter** — deterministic command that prints current central-plan stage/progress/blockers.
2. **Clean current-code observe restart** — restart/verify observe-only loop from current HEAD and current artifact schema.
3. **Observe health watchdog** — no-agent/system cron status check for stale writer/missing artifacts/live-submit anomaly.
4. **Latest-corpus OOS report verification** — ensure fresh artifacts now contain OOS calibration report and analytics surfaces it.
5. **Hyperliquid observe correctness audit** — verify current HIP-4 request/response shape and telemetry with tests.
6. **Cross-venue exact-equivalence blocker rollup** — tighten exact-equivalence taxonomy in artifacts/reports.
7. **Fee/probability source precedence slice** — harden economics-complete EV blocker provenance.
8. **Replay retention/provenance slice** — make candidate evidence auditable from raw signal to replay row.
9. **Forecast calibration offline experiment runner** — turn current suggested experiment contracts into deterministic offline trials.
10. **Plan progress dashboard integration** — emit central-plan progress and current blockers into PR/report markdown.

---

## 11. Premortem

**Frame:** It is 6 months from now. This central plan failed. We are identifying why before continuing.

### Most likely failure

The plan becomes another document in the pile. Future work continues citing older roadmaps opportunistically, percentage reports drift, and implementation keeps adding useful diagnostics without forcing the next hard evidence gate. The repo looks more instrumented, but still cannot answer: “which exact family/category/source is repeatably positive after costs and executable constraints?”

### Most dangerous failure

A report-only readiness surface is misread as permission to trade. A field named `candidate`, `ready`, or `eligible` leaks into human or runtime interpretation before economics/replay/OOS gates are complete. Tiny capital is then exposed based on green tests and dashboards, not on verified after-cost live-like evidence.

### Hidden assumption

We are assuming that better diagnostics will naturally converge into profitability evidence. They will not unless every stage has a hard exit gate that either advances to the next evidence layer or explicitly falsifies the path.

### Plan changes from premortem

- This document is the single denominator for `% complete`; older plans are source material only.
- Each stage has weighted progress and exit gates, not just task lists.
- Stage 1 forces clean current-code observe data before interpreting stale corpora.
- Stage 2-5 exit gates require non-zero evidence/support, not just blocker taxonomy.
- Stage 6 is a separate PR and requires explicit user approval.
- The next 10 iterations are ordered to reduce plan drift: plan pointer cleanup, status reporter, clean observe, then hard evidence gates.

### Pre-execution checklist for every future slice

- [ ] Name the central-plan stage/substage and expected percentage delta.
- [ ] State non-goals and safety invariants.
- [ ] Add RED/focused tests first for code changes.
- [ ] Run targeted tests and full gates before push.
- [ ] Run/report safety scan for affected paths.
- [ ] Update PR body with central-plan percentage and evidence.
- [ ] Final Telegram report includes: current central-plan %, active slice %, next blocker.

---

## 12. Reporting template

Use this compact format after every iteration:

```text
Central plan: <X>% complete
Stage: <stage/substage>
This slice: <100% if committed/pushed, else status>
PR: <url>
HEAD: <sha>
Verification: <targeted/full gates>
Safety: no live/canary/runtime policy change; live readiness remains 0% unless Stage 6 explicit PR
Main blocker now: <blocker>
Next iteration: <stage/substage + one-line objective>
```

---

## 13. Completion definition

This central plan is complete only when one of these happens:

1. **Positive path:** one specific family/category/source has survived all evidence gates and completed a separately approved tiny canary with clean reconciliation.
2. **Falsification path:** the system has enough clean observe/replay/OOS evidence to conclude that current paths are not repeatably profitable after costs, and the next pivot is explicitly chosen.

A pile of diagnostics, green tests, or a pretty dashboard is not completion.
