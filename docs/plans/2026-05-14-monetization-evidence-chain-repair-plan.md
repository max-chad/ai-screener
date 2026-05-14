# Monetization Evidence Chain Repair Implementation Plan

> **For Hermes:** Use subagent-driven-development skill to implement this plan task-by-task.

**Goal:** Move `ai-screener` from observe-only activity toward a truthful tiny-live-canary evidence chain by repairing upstream exact-equivalence, probability, fee, freshness, and observe reliability blockers without enabling live trading.

**Architecture:** Keep every slice advisory-only and fail-closed. Fix evidence production before reports: normalize contract semantics, reduce garbage cross-venue pairs, source probability/fee/freshness inputs with provenance, and only then rank monetization candidates. A result of “no edge, but with a specific blocker” is a successful outcome.

**Tech Stack:** Python, pytest, existing observe artifacts under `data/observe/artifacts`, OpenClaw PR workflow, Hermes cron observe scripts.

**Safety boundary:** No live submit/cancel/replace, no signer/private-key paths, no `/exchange` enablement, no canary/scale-up/deploy authorization. `execution_blocked=true`, `deploy_authorized=false`, live caps remain zero.

---

## Current evidence snapshot

Latest observed blockers from the production corpus and artifacts:

- Observe pipeline is active, but not monetizable:
  - `execution_mode=paper`, `live_allowed=0`, `executions_submitted=0`, `live_submit_attempts_in_cycle=0`.
  - Forecast corpus is no longer structurally empty: `forecast_dataset_after_cycle_rows` reached five figures after the cross-cycle label fix.
- Cross-venue arbitrage is completely blocked:
  - `exact_pair_count=0 / 10000`.
  - `ev_available_count=0 / 10000`.
  - Dominant reasons: `missing_underlying`, `missing_target_price`, `rules_evidence_mismatch`, `expiry_mismatch`, `missing_settlement_source`, `settlement_source_mismatch`.
- Hyperliquid probability is unavailable:
  - `invalid_spot_price`, `invalid_annualized_volatility`, `invalid_time_inputs`.
- Fee provenance is blocking:
  - `fee_state_counts={'missing_fee': 10000}`.
- Quote freshness is not ready:
  - stale quote/book timestamps and endpoint errors persist.
- Observe reliability has operational noise:
  - stale/dead writer lock alerts can appear after killed/overlapped runs.
  - wide runs can approach/exceed a 30-minute cron cadence.

---

## Root-cause conclusions

1. **More passive collection will not fix the main blockers.** We are repeatedly collecting rows that cannot become EV-available because the upstream semantics/provenance are missing.
2. **Polymarket normalization is under-extracted.** `src/venues/polymarket_adapter.py` usually leaves `underlying` and `target_price` empty even when question/rules text contains crypto price-binary semantics.
3. **Exact-equivalence semantics are both too strict and not strict enough.** Raw cross-venue `rules_text` equality is structurally impossible, but side/polarity is not currently checked. Exactness should compare canonical settlement dimensions, not prose equality.
4. **Cross-venue pairing is too broad.** `build_cross_venue_equivalence_artifact` classifies a large cross product, producing mostly garbage pairs instead of focused plausible pairs plus explicit prefilter blockers.
5. **Probability/fee/freshness are provenance problems.** We need auditable sources for spot, volatility, now time, fee state, and quote timestamps; we should not infer them from confidence or use zero-fee defaults.
6. **Observe cadence needs reliability hardening.** The data plane must be non-overlapping and bounded before long evidence windows are trusted.

---

## Target end-state before tiny live canary can even be discussed

A narrow segment can be considered for a separate tiny-live-canary PR only when all are true:

- Exact settlement equivalence exists for the traded contract class, including side/polarity.
- Probability is available from an auditable source or a calibrated model that beats market baseline out-of-sample.
- Fee/spread/slippage/adverse-selection costs are present and conservative.
- Quote freshness and executable-depth evidence are ready for the focused subset.
- Strict replay rows are `fill_qualified=true` and `markout_eligible=true`.
- Mean/median/lower-confidence-bound net PnL are non-negative/positive under documented thresholds.
- Runtime readiness blockers are separately cleared in a reviewed deploy/canary PR.

Until then, all outputs remain advisory-only.

---

## Phase 0: Observe reliability and freshness truthfulness

### Task 0.1: Add no-overlap guard for observe cron

**Objective:** Prevent overlapping wide observe runs and stale-lock churn.

**Files:**
- Modify: `/root/.hermes/scripts/ai_screener_observe_only.sh` or `deploy/scripts/observe-only-cycle.sh`
- Test: shell smoke + watchdog run

**Steps:**
1. Add a process-level `flock` around the observe script.
2. If lock is busy, exit `0` with a compact log line: `skipped_due_to_active_observe`.
3. Keep the existing Python writer lock; this shell lock protects cron overlap before Python starts.
4. Verify no second observe process starts while one is active.

**Acceptance:** No overlapping `src.run_cycle` processes under repeated manual cron triggers; skipped runs are silent or compact, not critical alerts.

### Task 0.2: Align run duration and schedule

**Objective:** Make the wide observe schedule compatible with real p95 runtime.

**Files:**
- Modify: cron job schedule or `/root/.hermes/scripts/ai_screener_observe_only.sh`
- Modify if needed: `deploy/scripts/observe-only-cycle.sh`

**Steps:**
1. Measure recent run durations from logs.
2. Either increase wide observe cadence to 60 minutes or reduce workload so p95 < 30 minutes.
3. Add an explicit max runtime with clean process-group cleanup if using shell timeout.
4. Keep health watchdog cadence separate.

**Acceptance:** A wide observe run does not get killed mid-cycle by scheduler overlap/timeout under normal conditions.

### Task 0.3: Split quote freshness semantics

**Objective:** Distinguish fresh fetch evidence from old provider/level timestamps.

**Files:**
- Modify: `src/ingest/polymarket_ingestor.py`
- Modify: `src/venues/polymarket_adapter.py`
- Modify if needed: `src/signals/cross_venue_outcome_arbitrage.py`
- Tests: `tests/ingest/` or existing Polymarket ingestor tests

**Steps:**
1. Keep separate fields for request start, response received, collector snapshot, provider book timestamp, and level/order timestamp.
2. Make freshness readiness use the evidence needed for downstream executable quote decisions.
3. Keep provider/level staleness visible as diagnostic blockers when relevant, but do not conflate old resting-order timestamps with a stale HTTP fetch unless proven.
4. Add tests for fresh collector timestamp with old level timestamp.

**Acceptance:** Artifact explains whether stale is collector-fetch stale, provider-book stale, or level-timestamp stale.

### Task 0.4: Make endpoint errors actionable

**Objective:** Replace opaque endpoint error counts with small redacted samples.

**Files:**
- Modify: `src/ingest/polymarket_ingestor.py`
- Modify if needed: `src/clients/polymarket_client.py`
- Tests: endpoint error telemetry tests

**Steps:**
1. Extend `_safe_call` telemetry with endpoint, exception class, HTTP status if available, retry-exhausted flag, and redacted message sample.
2. Preserve aggregate counts.
3. Add artifact summary fields and watchdog findings for persistent endpoint degradation.

**Acceptance:** `gamma_markets_keyset` and `get_book` failures are diagnosable without reading raw logs.

---

## Phase 1: Cross-venue exact-equivalence repair

### Task 1.1: Add Polymarket crypto price-binary extraction

**Objective:** Populate canonical settlement fields from Polymarket question/rules/title when unambiguous.

**Files:**
- Modify: `src/venues/polymarket_adapter.py`
- Test: `tests/venues/test_normalized_outcome_markets.py`

**Steps:**
1. Add helper such as `_polymarket_crypto_price_binary_spec(market)`.
2. Parse inputs from `question`, `event_title`, `slug`, `event_slug`, `rules_text`, `resolution_source`, and `end_date`.
3. Extract `underlying` (`BTC`, `ETH`, `SOL`, `HYPE`...), `target_price`, observation type, comparator/polarity, and canonical settlement source when unambiguous.
4. Mark terminal close/mark price markets as `priceBinary` only when rules support it.
5. Fail closed for path/barrier contracts: “any candle high/low,” monthly range barriers, unclear oracle, or ambiguous target.

**Acceptance:** Crypto price-binary Polymarket rows no longer have universal `missing_underlying`/`missing_target_price`; ambiguous markets remain non-exact.

### Task 1.2: Replace raw rules equality with canonical settlement-dimension exactness

**Objective:** Allow exactness only through canonical dimensions, not literal prose equality.

**Files:**
- Modify: `src/semantics/venue_equivalence.py`
- Test: `tests/semantics/test_venue_equivalence.py`

**Steps:**
1. Keep requiring rules evidence on both sides.
2. Compare canonical dimensions: underlying, contract class, expiry, target price, observation type, comparator/polarity, settlement source/oracle, and executable evidence.
3. Remove “raw `rules_text`/`rules_source` must be identical” as a direct exactness condition.
4. Keep `rules_evidence_mismatch` for conflicting/ambiguous canonical dimensions.
5. Preserve advisory-only and fail-closed fields.

**Acceptance:** Different venue prose can be exact only when canonical settlement terms match; Binance-vs-Hyperliquid oracle mismatch remains blocked.

### Task 1.3: Add side/polarity blocker

**Objective:** Prevent false exact matches between opposite sides.

**Files:**
- Modify: `src/semantics/venue_equivalence.py`
- Modify if needed: `src/venues/models.py`
- Tests: `tests/semantics/test_venue_equivalence.py`

**Steps:**
1. Define canonical polarity/comparator representation.
2. Map Polymarket YES/NO to positive/negative contract side only when rules are unambiguous.
3. Map Hyperliquid `side_0`/`side_1` only after confirming side meaning from outcome metadata.
4. If side meaning is unknown, fail closed with `side_polarity_unknown`.

**Acceptance:** Exactness requires side compatibility; unknown side semantics cannot trade.

### Task 1.4: Add cross-venue plausible-pair prefilter and reason leaderboard

**Objective:** Stop classifying garbage cross products while preserving diagnostic coverage.

**Files:**
- Modify: `src/signals/cross_venue_matching.py`
- Test: new or existing `tests/signals/test_cross_venue_matching.py`

**Steps:**
1. Prefilter pairs by venue, underlying, target price, expiry, contract class, and side when available.
2. Emit `prefilter_blocker_counts` separately from classified pair reasons.
3. Still classify plausible non-exact pairs so near-miss reasons are visible.
4. Keep artifact advisory-only and not-for-runtime-policy.

**Acceptance:** Pair counts shrink from broad cartesian garbage to plausible candidates; remaining zero-exact result points to specific blockers.

### Task 1.5: Smoke against fresh artifacts

**Objective:** Verify the repair changes the evidence shape, not trading behavior.

**Files:**
- No production code unless bugs found.

**Steps:**
1. Run targeted tests.
2. Run observe smoke with low limits.
3. Run one real observe cycle after merge/deploy of the PR branch.
4. Compare reason counts before/after.

**Acceptance:** Safety counters remain zero; diagnostics show fewer `missing_underlying`/`missing_target_price` for crypto price-binary rows or an honest explanation that no same-expiry markets exist.

---

## Phase 2: Probability availability with provenance

### Task 2.1: Add Hyperliquid probability input resolver

**Objective:** Make Hyperliquid binary probability available when public inputs are auditable.

**Files:**
- Modify: `src/run_cycle.py`
- Modify: `src/reporting/hyperliquid_probability_artifacts.py`
- Modify if needed: `src/forecast/hyperliquid_binary_price_model.py`
- Tests: `tests/reporting/` and `tests/forecast/`

**Steps:**
1. Default `now_ts_utc` to cycle runtime time with provenance when env is absent.
2. Resolve spot price per underlying from a public source or existing Hyperliquid market data.
3. Resolve annualized volatility per underlying from an explicit source or conservative unavailable reason.
4. Emit `spot_price_source`, `annualized_volatility_source`, `now_ts_utc_source`, and unavailable reasons per row.
5. Support per-underlying inputs, not one global spot/vol.

**Acceptance:** `available_count` can become nonzero only with auditable inputs; otherwise unavailable reasons are more specific.

### Task 2.2: Keep Hyperliquid probability separate from coordinator forecast probability

**Objective:** Avoid accidentally turning diagnostic probability into runtime policy.

**Files:**
- Modify if needed: `src/run_cycle.py`
- Tests: `tests/test_run_cycle.py`

**Steps:**
1. Store Hyperliquid model probability under a separate advisory namespace.
2. Do not write it into `forecast_probability` consumed by coordinator policy.
3. Add tests proving promotions/runtime decisions are unchanged.

**Acceptance:** Probability diagnostics improve without changing `promoted`, live readiness, or submit counters.

### Task 2.3: Improve forecast probability rejection diagnostics

**Objective:** Make `advisory_forecast_probability_available_count=0` actionable.

**Files:**
- Modify: `src/run_cycle.py`
- Modify if needed: `src/reporting/observe_analytics.py`
- Tests: `tests/test_run_cycle.py`, `tests/reporting/test_observe_analytics.py`

**Steps:**
1. Count unavailable reasons from the advisory forecast probability map.
2. Emit accepted/rejected scorecard segment counts.
3. Emit sample counts by family/horizon.
4. Keep no-probability as a blocker, not a synthetic zero.

**Acceptance:** Reports distinguish “no model accepted” from “accepted probability not persisted.”

---

## Phase 3: Fee/cost provenance and after-cost EV readiness

### Task 3.1: Add fee provenance resolver

**Objective:** Stop all cross-venue EV rows from being blocked by default `missing_fee` when an explicit trusted source exists.

**Files:**
- Modify: `src/run_cycle.py`
- Modify: `src/signals/cross_venue_outcome_arbitrage.py`
- Tests: `tests/signals/`, `tests/test_run_cycle.py`

**Steps:**
1. Resolve `fee_state` and `fee_source` before `build_cross_venue_outcome_arbitrage_artifact`.
2. Treat trusted category/market fee sources as non-blocking only when documented.
3. Keep `missing_fee` and `fallback_fee` blocking.
4. Emit `fee_bps`, `fee_source`, `fee_state`, `fee_provenance_ready`, and `fee_provenance_reason`.

**Acceptance:** Fee blockers become specific; no unknown fee becomes free trading.

### Task 3.2: Add cost attribution rollups

**Objective:** Make after-cost EV zero explainable.

**Files:**
- Modify: `src/validation/cross_venue_ev.py`
- Modify: `src/reporting/observe_analytics.py`
- Tests: EV/reporting tests

**Steps:**
1. Summarize row blockers by precedence: non-exact, missing fee, stale quote, missing capacity, non-positive after-cost edge.
2. Preserve exact row-level blockers.
3. Keep `min_after_cost_edge_bps=0` until enough evidence exists to tune.

**Acceptance:** `ev_available_count=0` has a ranked blocker ladder.

---

## Phase 4: Focused monetization ranking after evidence repairs

### Task 4.1: Re-run monetization report on repaired artifacts

**Objective:** Check whether any narrow segment becomes P1/P2 after evidence chain repairs.

**Files:**
- Existing: `src/reporting/monetization_report.py`
- No code changes unless report gaps are found.

**Steps:**
1. Run report on latest N cycles.
2. Inspect candidate, positive watch, noisy, insufficient, and kill segments.
3. Require strict replay qualification and after-cost evidence.

**Acceptance:** If no edge exists, report says exactly why. If a positive watch appears, it must be grounded in exact/probability/fee/fresh/fill-ready evidence.

### Task 4.2: Add paper-canary-only focused drilldown

**Objective:** Prepare a narrow paper-only experiment before any live discussion.

**Files:**
- Modify if needed: reporting modules only.
- Tests: reporting tests.

**Steps:**
1. Select at most 1–2 focused segments.
2. Emit target evidence plan: required cycles, samples, OOS windows, capacity, and stop conditions.
3. Keep this as paper/advisory-only.

**Acceptance:** A future tiny-live-canary PR has a concrete evidence checklist instead of vibes.

---

## Verification gates

For code slices:

```bash
python -m pytest <targeted-tests> -q
./scripts/lint.sh
./scripts/test.sh
./scripts/build.sh
./scripts/audit_gates.sh
```

For observe/runtime smoke:

```bash
# temp storage smoke only; paper mode, dry-run, kill-switch
AI_SCREENER_OBSERVE_MARKET_LIMIT=... deploy/scripts/observe-only-cycle.sh run
python -m src.reporting.monetization_report data/observe/artifacts --latest-n 8 --format json
python -m src.reporting.observe_health_watchdog --observe-storage-dir data/observe --exit-zero-on-alert
```

Required safety assertions in every slice:

- `live_allowed=0`
- `executions_submitted=0`
- `live_submit_attempts_in_cycle=0`
- `executor_dry_run=true`
- `executor_force_block=true`
- `kill_switch=true`
- no signer/private-key path touched
- no `/exchange` enablement

---

## Premortem

**Frame:** Six months from now, this plan failed. We are identifying why before executing it.

**Most likely failure:** We polish reports and blocker labels while exact-equivalence/probability/freshness inputs remain structurally unavailable. The system looks more sophisticated but still has `ev_available=0`.

**Most dangerous failure:** To show progress, we loosen exact-equivalence, probability, fee, or freshness gates and manufacture positive EV from non-equivalent or stale contracts. That would turn a diagnostics project into a money-losing live system.

**Hidden assumption:** That cross-venue Polymarket/Hyperliquid edge exists in the sampled universe once parsing is fixed. It may not. The plan must be allowed to conclude “no tradable edge here” without weakening gates.

**Plan changes from premortem:**

- Put observe reliability and freshness semantics before monetization ranking.
- Treat cross-venue exactness as canonical-dimension equality plus side/polarity, not raw title/rules similarity.
- Require probability and fee provenance before EV can be counted.
- Preserve fail-closed blockers as a successful outcome when they are more specific.
- Defer any live/canary work to a separate PR after evidence gates pass.

**Pre-execution checklist:**

- [ ] Current branch/PR reconciled; no direct main push.
- [ ] Observe cron active but non-overlap strategy chosen.
- [ ] Existing artifacts backed up or treated as immutable historical baseline.
- [ ] Tests planned for every fail-closed blocker being changed.
- [ ] Full gates and audit gates run before publishing.
- [ ] Independent review requested for exactness/probability/fee/freshness semantics.

---

## Execution order recommendation

1. Phase 0: observe no-overlap + freshness semantics + endpoint telemetry.
2. Phase 1: Polymarket crypto price-binary extraction + canonical exact-equivalence + side/polarity + prefilter leaderboard.
3. Phase 2: Hyperliquid probability inputs and advisory forecast rejection diagnostics.
4. Phase 3: fee provenance and EV blocker attribution.
5. Phase 4: focused paper monetization drilldown.

The first implementation PR should be Phase 0 + the smallest Phase 1 diagnostic slice if scope allows. Do not attempt all phases in one code slice.
