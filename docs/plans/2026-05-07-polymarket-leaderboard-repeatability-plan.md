# Polymarket Leaderboard Repeatability Implementation Plan

> **For Hermes:** Use subagent-driven-development skill to implement this plan task-by-task. Keep every slice observe-only/paper-only. This plan captures the verified takeaway from the Teletype/Kiyotaka leaderboard analysis: leaderboard PnL is useful for taxonomy, not proof of a reproducible small-capital edge.

**Goal:** Add category- and strategy-aware telemetry so ai-screener does not treat Polymarket leaderboard PnL, especially politics whale wins, as evidence of repeatable exploitable edge.

**Architecture:** Keep the existing simulation-first pipeline fail-closed. Add explicit category segmentation, strategy taxonomy labels, repeatability gates, and scorecard fields that separate one-off high-conviction wins from systematic edges that can be replayed, simulated, and tested at small size.

**Tech Stack:** Python telemetry/scorecard/reporting code under `src/`, existing observe/replay artifacts, tests under `tests/`, docs under `docs/plans/` and `docs/runbooks/`.

**Source context:** Teletype article `https://teletype.in/@cryptotimurka/top-poly` was read and partially verified on 2026-05-07. The strategic taxonomy is useful, but exact figures are not audit-grade: key PnL numbers for Theo4/swisstony/kch123/alexmulti roughly match current Polymarket profile data; crypto leader and MonsieurDimanche claims have material discrepancies; Kiyotaka API methodology is opaque.

---

## Operating Principle

Do not trust leaderboard PnL as proof of reproducible edge.

Especially for politics whales, a large PnL can be one election/event call rather than a repeatable strategy. In MVP and canary readiness, prioritize only signals that can be:

- replayed from historical point-in-time evidence;
- simulated with realistic execution costs and fill constraints;
- repeated across independent cycles/days/market families;
- executed at small size without relying on whale-scale conviction or liquidity assumptions.

---

## Verified Lessons to Encode

1. **Leaderboards mix different jobs.**
   - Politics high-conviction whales: few positions, huge PnL per position, low repeat count.
   - Sports systematizers: many positions, low PnL per position, infrastructure/model dependent.
   - Cross-category universalists: broad coverage, hard to verify without category-specific diagnostics.

2. **Category is a first-class dimension.**
   - Politics, sports, crypto, and other categories must not share a single profitability gate without segment diagnostics.
   - A global positive result can hide that only one non-repeatable event drove the score.

3. **Concentration and selectivity are independent.**
   - A trader can be 100% concentrated in one category and still be either high-conviction/low-count or high-volume/systematic.
   - ai-screener should track both category concentration and observation/position count.

4. **Leaderboard figures are research hints, not acceptance criteria.**
   - The article's strategic claims are useful, but exact numbers should not be copied as ground truth because Kiyotaka's endpoint, definitions, period, and wallet aggregation rules are not reproducible from the article.

---

## Proposed Implementation Tasks

### Task 1: Add repeatability gates to profitability scorecards

**Objective:** Prevent one-off wins or sparse categories from being promoted as reproducible edge before adding softer taxonomy labels.

**Actual repo anchor:** Current monetization/canary advisory promotion is built in `src/validation/profitability_scorecards.py` and surfaced through `src/reporting/shadow_pnl_artifacts.py`, `src/reporting/monetization_report.py`, and `src/run_cycle.py`. There is no first-class category field on `ShadowTradeObservation` yet; the first safe slice therefore gates repeatability at the existing family/market/cycle/day level, then later adds category segmentation once category source/provenance is explicit.

**Files:**
- Modify: `src/validation/profitability_scorecards.py`
- Test: `tests/validation/test_profitability_scorecards.py`

**Steps:**
1. Add conservative config thresholds for independent cycles, independent days, and distinct market IDs per family.
2. Emit advisory/non-runtime repeatability fields on every family profitability scorecard:
   - `independent_cycle_count`;
   - `independent_day_count`;
   - `market_family_count` (current implementation: distinct `market_id` count within the family segment);
   - `category_repeatability_met`;
   - `repeatability_blockers`.
3. Make missing/under-threshold repeatability evidence fail canary gates while keeping all fields advisory-only / not-for-runtime-policy.
4. Add RED tests where a single large positive market is blocked despite high PnL.
5. Add tests where repeated small positive fill-qualified observations can pass the repeatability gate only after thresholds are met.

**Acceptance criteria:** A Theo4-style single/rare politics outcome cannot make the advisory family scorecard a `candidate_live_canary` by itself.

**Implementation checkpoint (2026-05-07):** Implemented in PR #21 after consolidating the superseded PR #22 work into the active plan PR. `ProfitabilityScorecardConfig` now exposes `min_independent_cycle_count`, `min_independent_day_count`, and `min_market_family_count`; every family scorecard emits repeatability counts/blockers with advisory-only/non-runtime flags. Regression tests cover sparse one-off positive PnL being downgraded and repeated positive evidence clearing the thresholds.

---

### Task 2: Add category segmentation to scorecard outputs

**Objective:** Make every profitability/replay summary report metrics by Polymarket category as well as globally.

**Files:**
- Inspect/modify: `src/reporting/`, `src/signals/`, `src/run_cycle.py`, and the observation ingestion path that can supply trusted Polymarket category metadata.
- Test: relevant scorecard/reporting tests under `tests/`

**Steps:**
1. Identify the canonical category source/provenance and add it to the observe/replay artifact schema without guessing from titles.
2. Add per-category buckets for at least: `politics`, `sports`, `crypto`, `other`, and `unknown`.
3. For each bucket, report:
   - observations/rows;
   - replay-qualified rows;
   - fill-qualified rows;
   - net PnL / net probability edge after costs;
   - lower confidence bound;
   - blocker counts.
4. Add tests proving a mixed-category fixture emits both global and per-category metrics.
5. Run the targeted reporting tests.

**Acceptance criteria:** A positive global score cannot be inspected without seeing which category produced it and how much strict replay coverage that category had.

**Implementation checkpoint (2026-05-07):** Implemented in PR #21. `DecisionJournalEntry`, `ShadowTradeInput`, and `ShadowTradeObservation` now preserve `market_category`, `market_category_source`, and `market_tags`; `run_cycle` derives category only from explicit category or trusted Polymarket `market_tags` metadata and otherwise emits `missing`/unknown defaults. `shadow_pnl_artifacts` now includes advisory-only `category_rollups` keyed by category/source with observation, trade-candidate, market, replay row, fill-qualified, markout-eligible, net entry edge, resolved net PnL, LCB, and blocker-count metrics. These fields are diagnostic only and explicitly `not_for_runtime_policy`.

---

### Task 3: Wire category repeatability into MVP/canary readiness artifacts

**Objective:** Extend the Task 1 family-level repeatability gate to category-aware readiness once Task 2 has trusted category metadata.

**Files:**
- Inspect/modify: readiness/governance/reporting code under `src/`
- Test: readiness/governance/reporting tests under `tests/`

**Steps:**
1. Consume the per-category scorecard buckets from Task 2.
2. Add category-level readiness fields:
   - `min_replay_qualified_rows_met`;
   - `category_repeatability_met`;
   - `category_repeatability_blockers`;
   - category-level independent cycle/day/market counts.
3. Set conservative defaults: missing category/repeatability field means false/blocker.
4. Require per-category evidence before a category can contribute to canary readiness.
5. Add tests where a single large positive category is blocked despite high PnL.

**Acceptance criteria:** Category-aware readiness cannot be satisfied by a sparse politics/event segment even if global/family PnL is positive.

**Implementation checkpoint (2026-05-07):** Implemented in PR #21. Phase 3 governance now consumes Task 2 `category_rollups` and emits advisory-only `phase3_category_readiness_rows` with `min_replay_qualified_rows_met`, `category_repeatability_met`, `category_repeatability_blockers`, replay-qualified counts, and category-level independent cycle/day/market counts. Family governance rows now carry `market_category`, `category_repeatability_met`, and `category_repeatability_blockers`; missing category/readiness evidence fails closed, and sparse positive categories are blocked from `advisory_allowlist_review` while remaining paper/watch diagnostics only.

---

### Task 4: Add strategy taxonomy labels to telemetry

**Objective:** Classify observed candidate clusters into high-conviction, high-volume/systematic, or cross-category/broad patterns for diagnostics only.

**Files:**
- Inspect/modify: telemetry/reporting modules under `src/reporting/` or `src/signals/`
- Test: focused taxonomy tests under `tests/`

**Steps:**
1. Define non-trading diagnostic labels:
   - `high_conviction_sparse`: low count, high concentration, high per-observation edge/PnL;
   - `systematic_volume`: high count, low per-observation edge, many repeated markets/cycles;
   - `cross_category_broad`: multiple categories, no dominant category above a configurable share;
   - `uncategorized_insufficient_evidence`.
2. Track label inputs:
   - category share;
   - observation/position count;
   - PnL/edge per qualified observation;
   - category count;
   - repeatability counts.
3. Keep labels informational; do not let labels override hard readiness gates.
4. Add tests covering sparse whale-like fixtures and high-volume fixtures.

**Acceptance criteria:** Reports explain what kind of apparent edge is being observed without using the label as permission to trade.

**Implementation checkpoint (2026-05-07):** Implemented in PR #21 as advisory-only telemetry. `shadow_pnl_artifacts` now emits `strategy_taxonomy_rows` with schema/advisory/not-for-runtime flags and per-family labels for `high_conviction_sparse`, `systematic_volume`, `cross_category_broad`, and `uncategorized_insufficient_evidence`. The taxonomy inputs include dominant category/share, category count, fill-qualified count, independent cycles/days, distinct market count, mean entry edge, and mean resolved PnL. Phase 3 governance carries the strategy label into family rows for operator diagnostics, but labels do not override category repeatability/readiness blockers and cannot promote a family into allowlist review.

---

### Task 5: Add leaderboard-derived caution notes to reports/runbooks

**Objective:** Encode the analysis lesson in operator-facing docs and generated summaries.

**Files:**
- Modify/create: `docs/runbooks/` note or extend existing MVP/prelive runbook
- Optionally modify: generated report text under `src/reporting/`
- Test: snapshot/text tests if generated report output changes

**Steps:**
1. Add a short runbook section: “Leaderboard PnL is taxonomy, not proof.”
2. Document the verified caveats:
   - article useful but exact numbers partially inconsistent;
   - Kiyotaka methodology opaque;
   - Polymarket profile PnL/marketsTraded may not equal Kiyotaka category trading PnL/positions.
3. Add report warning when a segment's positive result is dominated by one market/day/category.
4. Add tests if report output is generated from code.

**Acceptance criteria:** Future operators reviewing a profitable-looking scorecard see whether the result is repeatable or just a concentrated anecdote.

**Implementation checkpoint (2026-05-07):** Implemented in PR #21. Added `docs/runbooks/leaderboard-repeatability-cautions.md` with the operator rule “Leaderboard PnL is taxonomy, not proof” and the Kiyotaka/article/profile caveats. Phase 3 governance rows now emit advisory-only `operator_caution_notes`; monetization markdown renders a “Phase 3 leaderboard caution notes” section for sparse/dominated positives. These notes do not affect readiness, allowlist, submit paths, thresholds, or runtime policy.

---

### Task 6: Add anti-middle diagnostics

**Objective:** Detect “a little bit of everything” behavior that produces noisy, non-actionable experiments.

**Files:**
- Inspect/modify: scorecard/diagnostic modules under `src/`
- Test: focused diagnostics tests

**Steps:**
1. Add diagnostic fields:
   - `category_entropy` or equivalent concentration metric;
   - `dominant_category_share`;
   - `qualified_rows_by_category`;
   - `edge_lcb_by_category`;
   - `segment_stability_blockers`.
2. Emit a blocker/warning when:
   - global sample is spread across categories;
   - no category has enough qualified rows;
   - no category has positive LCB after costs;
   - global average looks better than every stable subsegment.
3. Add tests where global result is positive but every category subsegment is unstable/underpowered.

**Acceptance criteria:** The system does not reward unfocused broad sampling unless a stable subsegment survives diagnostics.

**Implementation checkpoint (2026-05-07):** Implemented in PR #21 as advisory anti-middle telemetry. Strategy taxonomy rows now emit `category_entropy`, `qualified_rows_by_category`, `edge_lcb_by_category`, and `segment_stability_blockers`; Phase 3 rows carry segment blockers into operator caution notes without using them as runtime policy. Added a regression where global edge/PnL is positive but every trusted category subsegment is underpowered or has non-positive LCB evidence. Hardening follow-up: Phase 3 governance now also requires the family’s own trusted category slice (`qualified_rows_by_category`) to clear the category row threshold before allowing advisory allowlist review, preventing one family from borrowing category readiness accumulated by unrelated families.

---

## Validation Plan

Run targeted tests after each slice, then full repo gates before PR update:

```bash
./scripts/lint.sh
./scripts/test.sh
./scripts/build.sh
```

Additional manual validation:

- Inspect latest observe/replay artifacts and confirm new fields are present with fail-closed defaults.
- Confirm all readiness/canary paths remain disabled when repeatability evidence is missing.
- Confirm docs and report warnings do not claim the Teletype/Kiyotaka figures as authoritative.

---

## Non-goals

- No live trading enablement.
- No threshold relaxation.
- No wallet-copying or leaderboard-following strategy.
- No attempt to clone politics whale behavior for small-capital MVP.
- No dependency on Kiyotaka API unless its endpoint/methodology becomes reproducible and licensed/usable.
- No new write/trade side effects.

---

## Premortem

**Frame:** 6 months from now this plan failed; ai-screener wasted cycles chasing leaderboard-like PnL stories and still did not find a repeatable small-capital edge.

**Most likely failure:** we added labels and docs but did not wire repeatability into readiness. Reports looked smarter, yet a sparse positive segment still made its way into promotion because global PnL/EV stayed the easiest metric to optimize.

**Most dangerous failure:** a politics/event-driven sparse signal was mistaken for an executable strategy. It passed paper review due to one large historical outcome, then failed live because the opportunity was non-repeatable, liquidity/size assumptions were wrong, or the next event had different information dynamics.

**Hidden assumption:** taxonomy is enough. It is not. The taxonomy only helps if promotion gates require strict replay coverage, independent samples, category stability, and realistic small-size execution.

**Plan changes from premortem:**

- Put repeatability gates before taxonomy labels in implementation order.
- Make missing repeatability fields hard blockers, not warnings.
- Require per-category subsegment diagnostics before global promotion.
- Keep leaderboard-derived labels informational only.
- Add tests where high total PnL fails because it is sparse/non-repeatable.

**Pre-execution checklist:**

- [ ] Identify the canonical scorecard/readiness artifact builders before editing.
- [ ] Confirm existing safety defaults: paper/dry-run/force-block/kill-switch remain unchanged.
- [ ] Define minimum repeatability thresholds as config with conservative defaults.
- [ ] Add RED tests for sparse one-off positive PnL being blocked.
- [ ] Verify full `./scripts/lint.sh`, `./scripts/test.sh`, and `./scripts/build.sh` before PR publication.
