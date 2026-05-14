# Edge Unblocking Implementation Plan

> **For Hermes:** Implement as one cumulative advisory-only PR slice, TDD first, with bounded diff-only review at risk boundaries.

**Goal:** Move ai-screener from honest structural-zero monetization diagnostics toward nonzero, auditable edge evidence without weakening live/canary safety gates.

**Architecture:** Repair the upstream evidence chain in order: exact settlement equivalence, trusted probability provenance, verified fees/costs, quote freshness, fill-qualified replay, then after-cost EV. Every step remains advisory-only / not-for-runtime-policy and must make blockers more specific rather than relax them.

**Current baseline from cycle `1778790036`:** 1109 candidates scanned/proposed/rejected; 2184 cross-venue candidate pairs; 0 exact pairs; 0 probability rows; 40/40 cross-venue rows fee-blocked by fallback fee; quote freshness false with 196 stale provider/book row issues; 0 fill-qualified replay rows; 0 positive after-cost EV.

---

## Safety boundary

- No live submit/cancel/replace.
- No `/exchange` enablement.
- No signer/private-key access.
- No live/canary/deploy authorization.
- Do not reduce exactness/probability/fee/freshness thresholds to manufacture positive EV.
- Runtime policy may only consume existing safe defaults; new diagnostics are advisory-only.

---

## Premortem

**Frame:** 6 months from now this plan failed.

**Most likely failure:** We polished downstream reports while upstream structural zeros persisted. Dashboards became more readable, but `exact_pair_count`, probability availability, fee provenance, freshness, and replay rows stayed zero.

**Most dangerous failure:** We decided the system was “overcautious” and softened exact-equivalence/probability/freshness/fee gates. The system then found apparent positive EV that was actually stale-book/non-equivalent/fallback-fee artifact noise.

**Hidden assumption:** Current fail-closed gates are mostly correct, and the only problem is missing evidence. Some gates may in fact be too coarse or conservative and could be suppressing a real but unproven edge.

**Plan changes from premortem:**
- Add a parallel “overcaution audit” for each blocker: distinguish true economic blocker from parser/provenance/reporting false negative.
- Do not delete blockers without replacing them with a stricter, better-scoped proof field.
- Track before/after funnel counts at every slice so we can tell whether we unlocked real evidence or just renamed zeroes.
- Add shadow-only counterfactual rows when safe: “would-have-passed-if-X-only” diagnostics, explicitly not actionable.

**Pre-execution checklist:**
- [ ] Latest observe snapshot captured before edits.
- [ ] Every code slice has RED tests first.
- [ ] Every softened condition is paired with a new proof field or separate non-actionable counterfactual.
- [ ] Targeted tests + full `./scripts/audit_gates.sh` before publish.
- [ ] Bounded diff-only review checks both false-positive edge and false-negative overcaution.

---

## Phase 0 — Baseline and overcaution instrumentation

### Task 0.1: Add compact funnel baseline report

**Objective:** Persist a deterministic before/after table for the current edge funnel.

**Files:**
- Modify: `scripts/analyze_money_readiness_snapshot.py`
- Test: `tests/scripts/test_analyze_money_readiness_snapshot.py`

**RED test:** Snapshot should include `edge_funnel` with counts for scanned, candidate pairs, exact pairs, probability available, fee-ready rows, freshness-ready, replay total/fill-qualified, EV available, positive-after-cost.

**Implementation:** Build `edge_funnel` only from latest artifacts; no runtime behavior.

**Verification:**
- `pytest tests/scripts/test_analyze_money_readiness_snapshot.py -q`

### Task 0.2: Add overcaution counters to decision review

**Objective:** Surface “blocked by missing proof” vs “blocked by observed negative evidence”.

**Files:**
- Modify: `scripts/analyze_money_readiness_snapshot.py`
- Test: `tests/scripts/test_analyze_money_readiness_snapshot.py`

**RED test:** If `exact_pair_count=0` because `missing_target_price`, decision review should include `overcaution_audit_candidates=["exactness_parser_false_negative_possible"]`, but still keep `can_tune_observe_thresholds=false`.

**Verification:** Same targeted snapshot tests.

---

## Phase 1 — Exact-equivalence unblocker

### Task 1.1: Emit non-exact sample leaderboard

**Objective:** Make `missing_target_price`, `missing_underlying`, `missing_expiry`, `settlement_source_mismatch`, and side-polarity failures inspectable with sample market ids/titles.

**Files:**
- Modify: `src/signals/cross_venue_outcome_arbitrage.py`
- Modify: `scripts/analyze_money_readiness_snapshot.py`
- Test: `tests/signals/test_cross_venue_outcome_arbitrage.py`
- Test: `tests/scripts/test_analyze_money_readiness_snapshot.py`

**RED test:** Artifact includes capped `non_exact_reason_samples` with redacted/no-secret fields and no full raw payloads.

**Expected result:** We can see which parser/extraction gap is suppressing exact pairs.

### Task 1.2: Repair Polymarket crypto price-binary extraction

**Objective:** Extract `underlying`, `target_price`, `expiry`, and settlement source from narrow question/title/slug patterns without using broad rules text as truth.

**Files likely:**
- `src/ingest/polymarket_ingestor.py` or existing Polymarket parser module
- `tests/ingest/test_polymarket_ingestor.py`
- `tests/signals/test_cross_venue_outcome_arbitrage.py`

**RED tests:**
- BTC/ETH/SOL/XRP price-above/below market extracts exact fields.
- Non-price thresholds like ETF AUM/market cap/volume/revenue do not extract as crypto binary.
- Ambiguous descriptions underfill instead of false-positive exactness.

**Acceptance:** `missing_target_price` / `missing_underlying` decrease on smoke data; false-positive exactness remains covered.

### Task 1.3: Side-polarity audit and repair

**Objective:** Convert `side_polarity_unknown` into explicit yes/no/up/down mapping where safe; keep mismatch blocked.

**Files:**
- `src/signals/cross_venue_outcome_arbitrage.py`
- related parser/tests

**RED tests:** Known YES-above / NO-below equivalents pass polarity; opposite side remains `side_polarity_mismatch`.

---

## Phase 2 — Probability provenance unblocker

### Task 2.1: Diagnose invalid Hyperliquid spot/vol inputs

**Objective:** Explain why latest probability rows show `invalid_spot_price` and `invalid_annualized_volatility`.

**Files:**
- Modify: `src/reporting/hyperliquid_probability_artifacts.py`
- Modify: likely Hyperliquid probability builder in `src/forecast/`
- Test: `tests/forecast/test_hyperliquid_binary_price_model.py`

**RED test:** Probability artifact includes capped `input_blocker_samples` with underlying, missing input names, source names, and no secrets.

### Task 2.2: Wire explicit spot/vol provenance maps

**Objective:** If valid spot/vol are present elsewhere in observe artifacts, pass them into probability builder with source provenance; if absent, report exactly which source is absent.

**Files:**
- `src/run_cycle.py`
- `src/forecast/*hyperliquid*`
- `tests/test_run_cycle.py`

**RED tests:**
- Per-underlying spot/vol maps produce `probability_provenance_ready=true` only with explicit sources.
- Missing ticker-specific entry fails closed without falling back to another asset.

**Acceptance:** `hyperliquid_probability.available_count > 0` on a controlled fixture/smoke if valid inputs exist.

---

## Phase 3 — Fee/cost provenance unblocker

### Task 3.1: Promote official fee evidence into cross-venue EV config

**Objective:** Replace `fallback_fee` in artifacts with verified `market_fee` only when source and timestamp are non-generic and parseable.

**Files:**
- `src/run_cycle.py`
- `src/signals/cross_venue_outcome_arbitrage.py`
- `src/validation/cross_venue_ev.py`
- `tests/test_run_cycle.py`
- `tests/signals/test_cross_venue_outcome_arbitrage.py`

**RED tests:**
- Valid fee source artifact + ISO timestamp produces `fee_provenance_ready=true`.
- Generic source strings and malformed timestamps still block.

**Acceptance:** Latest/smoke artifact can show fee-ready rows without changing runtime submit behavior.

### Task 3.2: Add adverse-selection/capacity placeholders as blockers, not defaults

**Objective:** Keep EV unavailable when adverse selection/capacity is missing, but expose exactly which input is next.

**Files:**
- `src/validation/cross_venue_ev.py`
- snapshot/report tests

**RED test:** Missing adverse-selection model blocks EV with named reason, not silent zero cost.

---

## Phase 4 — Freshness unblocker

### Task 4.1: Split real staleness from collection-latency artifact

**Objective:** Determine whether 9710s age comes from real provider stale book timestamps, clock/source parse bugs, or long-cycle decision delay.

**Files:**
- `src/ingest/polymarket_ingestor.py`
- `tests/ingest/test_polymarket_ingestor.py`
- snapshot tests

**RED tests:**
- Artifact reports `provider_age_seconds`, `decision_age_seconds`, `collector_latency_seconds`, and timestamp source counts.
- Fresh provider timestamp + long collector delay reports a different blocker than stale provider timestamp.

**Acceptance:** We do not relax 120s freshness; we make the age source actionable.

### Task 4.2: Reprobe near-candidate books closer to decision time, paper-only

**Objective:** If staleness is cycle-latency, add an advisory-only near-candidate reprobe before EV evaluation.

**Files:**
- `src/run_cycle.py`
- `src/ingest/polymarket_ingestor.py`
- tests in `tests/test_run_cycle.py` / ingest tests

**RED tests:** Reprobe is disabled for live submit and only affects advisory artifacts; endpoint caps are preserved.

---

## Phase 5 — Fill replay and after-cost EV

### Task 5.1: Generate fill-qualified shadow replay rows for exact/probability/fee/fresh candidates

**Objective:** Move from 0 replay rows to auditable paper fill simulation for eligible rows only.

**Files:**
- `src/validation/shadow_execution_replay.py`
- `src/sim/fill_simulator.py`
- `tests/validation/test_shadow_execution_replay.py`

**RED tests:**
- Eligible candidate creates `fill_qualified=true` replay row.
- Missing freshness/fee/probability keeps row blocked with reason.

### Task 5.2: Rank positive after-cost EV candidates as paper-only watch segments

**Objective:** Only after upstream proof exists, emit focused paper watch segments; never live canary.

**Files:**
- `src/reporting/monetization_report.py`
- `src/run_cycle.py`
- reporting tests

**RED tests:** Positive after-cost EV + fill-qualified replay produces `positive_watch`, not `candidate_live_canary`, unless separate live-readiness gates exist.

---

## Overcaution risk assessment

The risk is real but asymmetric.

**Where we may be overcautious:**
- Exactness may require fields that are inferable from market title/slug but currently not parsed.
- Freshness may be blocking because books are collected early and evaluated late, not because the market was stale when fetched.
- Fee provenance may block even when Polymarket fee is effectively known, because source/timestamp is not wired into artifacts.
- Probability may be unavailable due to plumbing/provenance gaps, not absence of signal.
- Governance `robustness_failed/regime_halt` may suppress all candidates before we can learn from paper-only markouts.

**Where overcaution is justified:**
- Non-exact cross-venue pairs are extremely dangerous: false edge is likely.
- Stale book edge is often fake edge.
- Missing fee/adverse-selection/capacity can turn small apparent spreads into losses.
- Missing probability means we are not measuring edge, only activity.

**Policy:** Do not lower gates directly. Add counterfactual diagnostics:
- `would_pass_if_exactness_parser_repaired`
- `would_pass_if_probability_provenance_available`
- `would_pass_if_fee_verified`
- `would_pass_if_fresh_reprobe_available`

These are useful for tuning and edge discovery, but must remain `not_for_runtime_policy=true`.

---

## Publish/verification plan

For each phase:

1. Add RED tests.
2. Implement minimal advisory-only change.
3. Run targeted tests.
4. Run smoke snapshot over latest artifacts.
5. For risk-bearing code, run bounded diff-only subagent review focused on false positives and false negatives.
6. Run full `./scripts/audit_gates.sh`.
7. Commit/push to PR #25 and update PR comment with before/after funnel counts.

## First execution slice recommendation

Start with **Phase 0 + Phase 1.1** in one slice:

- It is low live-risk.
- It tells us whether current blockers are real or parser false negatives.
- It directly addresses the overcaution question without weakening gates.
- It creates the measurement harness needed for the later repairs.
