# Profit Alpha Factory Implementation Plan

> **Status as of 2026-05-13:** historical/source roadmap. The active central denominator for future development and `% complete` reports is `docs/plans/2026-05-13-central-alpha-factory-development-plan.md`.

> **For Hermes:** Use `subagent-driven-development` or OpenClaw task slices to implement this plan task-by-task. Keep PR #23 observe-only; do not enable live/canary in this PR.

**Goal:** Turn the current safety/evidence infrastructure into a measurable alpha factory that can prove, falsify, and rank repeatable after-cost trading edges before any live capital is used.

**Architecture:** Keep the system fail-closed and evidence-first. First fix data coverage so Hyperliquid/cross-venue rows exist, then require economics-complete EV, then build OOS/repeatability scorecards and only later consider a separate tiny-canary PR. PR #23 remains Stage 0/1/2 infrastructure; live trading requires a later explicit approval.

**Tech Stack:** Python, JSONL artifacts, existing `src/ingest`, `src/venues`, `src/signals`, `src/reporting`, `src/forecast`, `src/sim`, `scripts/audit_gates.sh`, pytest/ruff/build scripts.

---

## Source Material

- Uploaded DOCX: `Чтобы_прибыль_потенциально_появилась__системе_нужно_перестать_быть.docx`
- Preserved extract: `docs/reviews/2026-05-09-profit-alpha-factory-review-extract.md`
- Current PR: https://github.com/max-chad/ai-screener/pull/23
- Existing closeout/evidence roadmap: `docs/plans/2026-05-09-pr23-closeout-and-evidence-roadmap.md`
- Existing security/scalability response: `docs/reports/2026-05-09-pr23-security-scalability-review-response.md`

## Central Diagnosis

PR #23 materially improves safety, fail-closed evidence, durable state, and artifact integrity. That is necessary but not profit evidence.

The uploaded review says the system is still mostly a machine for proving that observed edges are missing, incomplete, or non-tradable. To make profit *potentially* appear, the next roadmap must convert the repo into an `alpha + execution edge + evidence gating` factory:

1. choose one primary monetization path for the next stage;
2. repair the data coverage gap that produced `hyperliquid_rows == 0` and `cross_venue_ev_rows == 0`;
3. only count EV when fees, spread/slippage, adverse selection, capacity, and quote freshness are explicit;
4. measure opportunity survival through fill simulation, markout, closeout/resolution, OOS splits, and category-level lower-confidence bounds;
5. rank families by repeatability, not by one lucky positive result;
6. only open a tiny canary in a separate PR after after-cost OOS evidence exists.

## What Must Be Preserved

- **Observe-only posture:** `execution_mode == paper`, `executor_dry_run == true`, `live_allowed == 0`, `live_submit_attempts_in_cycle == 0`, `executions_submitted == 0`.
- **Fail-closed economics:** missing fee/spread/adverse/capacity evidence is not zero cost and must block readiness.
- **Runtime safety:** durable intent recovery, runtime state separation, file locks, kill switch, and completion markers are safety infrastructure, not trading readiness.
- **No market-universe narrowing for fake profit:** category isolation is allowed for evidence; cherry-picking to inflate global average is not.
- **Separate live authorization:** tiny live canary is a later PR with explicit approval, tiny caps, reconciliation, and no duplicate retries.

## Primary Monetization Choice

For the next stage, do **not** pursue live taker trading. The selected primary monetization mode is **offline/observe-only alpha factory**, not direct execution. Within that mode, only two family classes are in scope:

1. **Exact-equivalence / cross-venue opportunities** with real two-sided executable liquidity.
2. **Repeatable forecast edge** in specific categories, proven OOS and after costs.

Out of scope for this stage:

- live taker-only Polymarket trading;
- maker/liquidity provision as execution, until cancel/replace, queue position, fill probability, and inventory controls exist;
- semantic/rules arbitrage as a promoted trading path, until legal/resolution-risk handling and validation methodology are explicit;
- broad `scanner / forecast / diagnostics / replay / governance` expansion without a measurable family contract.

Taker-only Polymarket execution remains a later option only if after-cost evidence is strong enough. Maker/liquidity-provision economics are interesting, but require cancel/replace, queue position, fill probability, and inventory control before being promoted. Semantic/rules arbitrage may contain unique edge, but it remains research-only until it has OOS evidence gates comparable to forecast/cross-venue families.

## Thesis Coverage Matrix

- Review thesis: PR #23 improves safety but is not profit evidence.
  - Plan response: keep PR #23 observe-only; add profit roadmap as follow-up evidence program.
- Review thesis: current sample shows data coverage absence, not true no-edge.
  - Plan response: Workstream 1 separates `no Hyperliquid rows`, `no exact equivalence`, `stale quote`, `missing fee`, `missing capacity`, `negative after-cost edge`, and `true no-edge`.
- Review thesis: choose a primary way to make money.
  - Plan response: focus next stage on exact cross-venue and category-specific forecast alpha; no live taker shortcut.
- Review thesis: cost model must be central.
  - Plan response: Workstream 2 makes market/token/category fee sources, spread/slippage, adverse selection, capacity, and quote freshness mandatory for positive EV.
- Review thesis: opportunity gap is not money unless it survives execution.
  - Plan response: Workstream 3 stores quote timestamps, book levels, intended/executable notional, simulated fills, markout horizons, and closeout/resolution evidence.
- Review thesis: observe window must be statistically useful.
  - Plan response: Workstream 4 requires 12-24h minimum, 7 days preferred, 100+ cycles, 3+ days, 100+ fill-qualified rows, and category-level LCB.
- Review thesis: leaderboard should rank repeatability, not raw PnL.
  - Plan response: Workstream 5 adds an alpha leaderboard keyed by family/category/source with LCB, OOS win rate, stale/missing-cost rates, and capacity.
- Review thesis: research/paper/shadow/live stages must be separated.
  - Plan response: Stage ladder is explicit; PR #23 remains Stage 0/1/2; Stage 3 tiny canary requires separate PR.
- Review thesis: profit may not exist.
  - Plan response: blocker criteria include explicit falsification outcomes and stop/pivot decisions.

## Stage Ladder

### Stage 0: Observe Research

- No orders.
- Collect broad data.
- Classify missing evidence and blocker categories.
- No readiness claims.

### Stage 1: Paper Replay

- Simulate book-walk fills.
- Compute markouts and closeout/resolution PnL.
- No capital.

### Stage 2: Shadow Canary

- Pretend-submit only.
- Durable intent ledger and runtime blockers.
- Compare expected vs observed without external orders.

### Stage 3: Tiny Live Canary — Separate PR Only

- Explicit user approval.
- Tiny cap, allowlist, kill switch.
- `max_orders_per_cycle = 1` and tiny `max_notional_per_order`.
- Mandatory reconciliation.
- Unknown order state blocks new submit.

### Stage 4: Controlled Live

- Only after OOS positive evidence and tiny-canary positive evidence.
- Category caps, active exposure caps, alerting, rollback.

---

## Prioritized Workstreams

## Workstream 1: Data Coverage Sprint — make cross-venue rows non-zero

**Objective:** Produce non-zero Hyperliquid and cross-venue rows before interpreting EV.

**Target files:**

- Inspect/modify: `src/clients/hyperliquid_client.py`
- Inspect/modify: `src/ingest/hyperliquid_outcome_ingestor.py`
- Inspect/modify: `src/venues/hyperliquid_outcome_parser.py`
- Inspect/modify: `src/signals/hyperliquid_parity.py`
- Inspect/modify: relevant `src/run_cycle.py` artifact emission path
- Tests: `tests/clients/test_hyperliquid_client.py`
- Tests: `tests/ingest/test_hyperliquid_outcome_ingestor.py`
- Tests: `tests/signals/test_hyperliquid_parity.py`
- Tests: reporting/rollup tests that consume Hyperliquid/cross-venue counters

### Task 1.1: Add explicit Hyperliquid observe counters to cycle artifacts

**Objective:** Every cycle must state whether Hyperliquid was attempted, how many rows were normalized, and why zero rows happened.

**Steps:**

1. Write failing artifact/reporting test with an observe result containing zero Hyperliquid rows and an explicit blocker.
2. Add fields such as:
   - `hyperliquid_observe_attempted`
   - `hyperliquid_observe_row_count`
   - `hyperliquid_observe_blockers`
   - `hyperliquid_fresh_snapshot_count`
   - `hyperliquid_two_sided_book_count`
3. Ensure `hyperliquid_rows == 0` never collapses into `true_no_edge`.
4. Run targeted tests.

**Acceptance:** sample reports distinguish `no_hyperliquid_rows` from `true_no_edge`.

### Task 1.2: Normalize event identity and contract metadata

**Objective:** Hyperliquid outcomes must carry deterministic normalized event IDs and contract metadata needed for exact equivalence.

**Required row fields:**

- `normalized_event_id`
- `contract_class`
- `target`
- `expiry`
- `settlement_source`
- `outcome_side`
- `snapshot_ts`
- `received_ts`
- `book_freshness_ms`

**Acceptance:** tests prove identical source outcome metadata produces stable IDs, and missing class/target/expiry/settlement source is a blocker.

### Task 1.3: Add exact-equivalence candidate reason taxonomy

**Objective:** `cross_venue_ev_available_count == 0` must be explainable.

**Reason taxonomy:**

- `no_hyperliquid_rows`
- `no_exact_equivalence`
- `stale_quote`
- `one_sided_book`
- `insufficient_notional`
- `missing_fee`
- `missing_capacity`
- `negative_after_cost_edge`
- `true_no_edge`

**Acceptance:** report rollup emits counts by reason; no candidate with missing evidence is counted as EV-complete.

### Task 1.4: Run observe-only data coverage window

**Objective:** Accumulate enough rows to know whether the pipeline is populated.

**Command pattern:** use existing observe-only wrapper/preflight; do not bypass safety environment.

**Minimum gate before moving to Workstream 2:**

- `hyperliquid_observe_row_count > 0`
- `cross_venue_equivalence_row_count > 0`
- `cross_venue_arbitrage_row_count > 0`
- `cross_venue_ev_row_count > 0`
- no live submit attempts

If any of these remain zero, the output is still a data-coverage result, not an EV/profitability result. The reason taxonomy must explain the zero, but taxonomy alone does not satisfy the non-zero coverage gate.

**Production-quality target before readiness claims:**

- `>= 500` normalized Hyperliquid outcome rows
- `>= 100` exact-equivalence candidates
- `>= 20` EV-complete opportunities
- `>= 3` independent days

---

## Workstream 2: Economics-Complete EV Sprint

**Objective:** No candidate can be positive after-cost unless fee, spread/slippage, adverse selection, capacity, and quote freshness are explicit and trusted.

**Target files:**

- `src/sim/fill_simulator.py`
- expected-value / EV diagnostics modules under `src/`
- reporting/rollup files that count positive EV
- tests covering EV, fill simulation, Phase 3 governance, monetization reports

### Task 2.1: Make fee source provenance strict

**Objective:** Replace decorative fee fallbacks with explicit fee-source labels.

**Required fee states:**

- `known_zero_fee`
- `market_fee`
- `category_fee`
- `token_specific_fee`
- `fallback_fee`
- `missing_fee`

**Polymarket fee mechanics to preserve:**

- Pull fee parameters from actual market/token info, not static fallback constants.
- Distinguish fee-enabled from non-fee-enabled markets using market metadata.
- For taker fees, compute fee at the trade price using shares, fee rate, and the documented `p * (1 - p)`-style price term where applicable.
- Treat documented maker zero-fee as `known_zero_fee` only when verified from market info; do not assume maker rebates unless a rebate source is explicit.

**Acceptance:** `fallback_fee` and `missing_fee` block readiness and positive-after-cost counts.

### Task 2.2: Require taker cost completeness

**Objective:** Taker EV must include fee at price, spread/book-walk slippage, adverse tick/selection, book depth, quote age, and probability calibration uncertainty.

**Acceptance:** any missing taker component sets `economics_evidence_complete=false` and adds field-level blockers.

### Task 2.3: Model maker path as research-only until execution controls exist

**Objective:** Capture maker/rebate-aware economics without accidentally authorizing maker live execution.

**Required maker-only fields:**

- `maker_fee_or_rebate_source`
- `fill_probability_source`
- `queue_position_source`
- `adverse_selection_after_fill_source`
- `cancel_latency_source`
- `inventory_risk_source`

**Acceptance:** maker diagnostics can appear in research reports, but readiness remains blocked until cancel/replace and inventory controls exist.

### Task 2.4: Update positive EV counters

**Objective:** `positive_after_cost_count` only counts economics-complete rows.

**Acceptance:** tests prove rows with positive raw edge but missing fee/spread/adverse/capacity/freshness do not increment positive-after-cost counters.

---

## Workstream 3: Opportunity Survival Pipeline

**Objective:** Measure whether apparent opportunities survive executable quote checks, book-walk fills, markouts, and resolution/closeout.

**Pipeline:**

```text
raw signal
-> executable quote check
-> intended notional book walk
-> simulated fill
-> markout 5m / 30m / 2h / 24h
-> resolution or closeout PnL
-> OOS split
-> category stability
-> canary eligibility
```

**Target files:**

- `src/sim/fill_simulator.py`
- replay/markout modules under `src/`
- `src/reporting/*rollup*.py`
- `src/forecast/scorecards.py`
- matching tests under `tests/`

### Task 3.1: Persist execution replay evidence fields

**Required candidate fields:**

- `quote_ts`
- `received_ts`
- `bid_levels_used`
- `ask_levels_used`
- `intended_notional`
- `executable_notional`
- `fee_source`
- `adverse_selection_source`
- `category`
- `source`
- `order_identity`
- `markout_5m_bps`
- `markout_30m_bps`
- `markout_2h_bps`
- `markout_24h_bps`
- `closeout_ts`
- `closeout_price`
- `closeout_pnl_bps`
- `resolution_status`
- `resolution_pnl_bps`
- `final_survival_pnl_bps`

**Acceptance:** replay rows with missing timestamps, books, fee source, or order identity are ineligible for readiness. Rows without either valid closeout PnL or resolved final PnL cannot be counted as resolved or promoted beyond paper evidence.

### Task 3.2: Add survival labels

**Objective:** Every candidate should have a final survival status.

**Labels:**

- `raw_only`
- `quote_checked`
- `book_walk_fill_qualified`
- `markout_positive`
- `closeout_positive`
- `oos_eligible`
- `canary_eligible`
- `blocked_missing_evidence`
- `blocked_negative_after_cost`

**Acceptance:** reports show counts per survival label by family/category/source.

---

## Workstream 4: OOS / Repeatability Evidence Sprint

**Objective:** Prove edge is not a one-off or global average artifact.

**Target files:**

- `src/forecast/scorecards.py`
- forecast evaluation modules
- reporting scorecards and docs
- tests under `tests/forecast/` and `tests/reporting/`

### Task 4.1: Add strategy-family contract schema

**Fields:**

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

**Acceptance:** no family can emit a promotion label without this contract.

### Task 4.2: Enforce category-level promotion gates

**Forecast alpha gates:**

- Brier/log-loss beats market prior OOS.
- EV is positive after fee/spread/adverse/capacity.
- Repeatability spans independent cycles, days, and markets.
- Category isolation prevents borrowing readiness across unrelated categories.
- Capacity supports intended size.
- Freshness uses venue book timestamps, not stale Gamma metadata.
- Category-level lower confidence bound is positive.

**Acceptance:** global positive average cannot promote a category whose own LCB is <= 0 or evidence-sparse.

### Task 4.3: Run statistically useful observe window

**Minimum before tiny canary planning:**

- `cycles >= 100`
- `independent_days >= 3`
- `distinct_markets_per_candidate_family >= 20`
- `ev_complete_candidates >= 100`
- `fill_qualified_replay_rows >= 100`
- positive after-cost rows sufficient for LCB
- category-level `LCB_net_ev_bps > 0`
- stale/future quote blockers near zero
- missing economics blockers zero for promoted rows
- coverage across multiple market regimes or explicit `market_regime_coverage_insufficient` blocker
- full artifact retention for all cycles, including raw/normalized venue rows, candidate rows, EV inputs, blocker reasons, replay rows, and generated reports

**Preferred:** 7 days observe-only across multiple market regimes.

Reports must label the observed regime mix, for example high/low liquidity, high/low volatility, near/far expiry, and active/inactive news cycles where detectable. A single benign regime cannot justify canary readiness. Any retention gap in promoted rows blocks readiness, because the edge cannot be replayed or audited.

---

## Workstream 5: Alpha Leaderboard Without Self-Deception

**Objective:** Rank candidate families by repeatability and readiness, not raw PnL.

**Target files:**

- `src/forecast/scorecards.py`
- reporting artifacts / markdown report builders
- tests under `tests/forecast/` and `tests/reporting/`

### Task 5.1: Add leaderboard row schema

**Fields:**

- `family`
- `category`
- `source`
- `n_candidates`
- `n_fill_qualified`
- `n_resolved`
- `mean_net_ev_bps`
- `median_net_ev_bps`
- `lcb_net_ev_bps`
- `max_drawdown_proxy`
- `capacity_at_size`
- `stale_rate`
- `missing_cost_rate`
- `oos_win_rate`
- `readiness_label`

### Task 5.2: Add anti-self-deception rules

**Rules:**

- one huge positive trade cannot prove readiness;
- global positive with category LCB <= 0 cannot prove readiness;
- stale quotes are excluded from readiness;
- fallback fee rows are excluded from readiness;
- cross-venue readiness requires exact equivalence;
- advisory-only diagnostics cannot become runtime policy.

**Acceptance:** tests cover each exclusion rule.

---

## Workstream 6: Tiny Canary Readiness Plan — separate PR only

**Objective:** Define the later live/canary gate without implementing it in PR #23.

**Entry criteria:**

- Workstreams 1-5 pass.
- A selected family has OOS/category-level after-cost evidence.
- Execution replay and reconciliation are green.
- User explicitly approves a tiny-canary PR.

**Required canary controls:**

- `max_notional_per_order <= tiny_cap`
- `max_orders_per_cycle = 1`
- `max_daily_loss_cap`
- allowlist of markets/families/categories
- kill switch tested
- no duplicate retry submission
- mandatory reconciliation
- unknown order state blocks new submit

**Acceptance:** canary PR is impossible to merge without a fresh audit-gate run and an explicit user approval artifact.

---

## Blocker / Falsification Criteria

The roadmap must be willing to conclude that no profitable path exists yet.

- **No exact cross-venue opportunities:** cross-venue thesis is dead for this venue set or needs better venues.
- **Forecast beats market but after-cost negative:** model is analytically useful but not tradable.
- **Positive paper but stale/fill-unqualified:** execution illusion, not edge.
- **Positive one category with tiny capacity:** research win, not business.
- **Positive OOS and capacity:** candidate for tiny canary, not automatic live authorization.

Missing evidence is neither no-edge nor proof of edge. It is missing evidence.

## Validation Commands

Run after every implementation slice:

```bash
./scripts/audit_gates.sh
```

If the audit script is not yet available on a branch, run the repo registry checks directly:

```bash
./scripts/lint.sh
./scripts/test.sh
./scripts/build.sh
git diff --check
python -m compileall -q src tests
```

Targeted tests must be added for each new blocker and readiness gate before implementation.

## Premortem

**Frame:** six months from now this plan failed.

**Most likely failure:** the system collected more artifacts but still had sparse or missing Hyperliquid/cross-venue rows, then someone interpreted zeros as `no edge` or cherry-picked a tiny positive subset as `edge`.

**Most dangerous failure:** an apparent positive forecast/cross-venue result reached canary because missing fee/spread/adverse/capacity evidence was treated as clean zero cost in one downstream path.

**Hidden assumption:** if the safety/evidence plumbing is now trustworthy, enough edge will automatically appear. It might not; the plan must falsify strategies as eagerly as it promotes them.

**Plan changes from premortem:**

- Data coverage is Workstream 1 and blocks all EV interpretation.
- Positive EV requires explicit economics completeness in every counter and report.
- Category-level LCB and OOS gates are mandatory; global averages cannot promote readiness.
- Tiny canary is moved to a separate PR with explicit approval and tiny caps.
- Falsification outcomes are written into the plan so `no profit` is an acceptable result, not a hidden failure.

**Pre-execution checklist:**

- [ ] Confirm PR branch remains observe-only and all live-submit counters are zero.
- [ ] Confirm Hyperliquid/cross-venue zero rows are classified by reason, not interpreted as no-edge.
- [ ] Confirm no positive-after-cost counter can increment on missing/fallback economics.
- [ ] Confirm category-level readiness cannot be borrowed from unrelated categories.
- [ ] Confirm any tiny-canary work is deferred to a separate explicitly approved PR.

## Immediate Execution Order

1. If added to PR #23, commit this review extract and roadmap as **docs-only alignment**. Do not implement alpha-factory workstreams, canary logic, or live execution changes in PR #23.
2. Keep PR #23 focused on safety/evidence closeout and do not add new live execution scope.
3. After PR #23 is ready/merged, open the next implementation slice: **Data Coverage Sprint**.
4. Implement Workstream 1 with tests first and run an observe-only data coverage window.
5. Only after non-zero data coverage, implement Workstream 2 economics-complete EV tightening.
6. Then implement opportunity survival, OOS/repeatability, and alpha leaderboard in separate safe slices.
7. Revisit tiny canary only after the evidence gates above produce an OOS/category-positive candidate.
