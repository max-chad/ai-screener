# Merged External Review + Monetization Evidence Roadmap

> **For Hermes:** Use subagent-driven-development skill to implement this roadmap task-by-task. Keep canary/live work split from advisory evidence-chain work unless the user explicitly approves a separate runtime-safety PR.

**Goal:** Merge the credible parts of `Summary.docx` external review with the current monetization evidence-chain plan so `ai-screener` can progress toward real profitability without weakening fail-closed safety gates.

**Source material:**

- External review extract: `docs/reviews/2026-05-14-summary-external-review-extract.md`.
- Existing plan: `docs/plans/2026-05-14-monetization-evidence-chain-repair-plan.md`.
- Current PR branch: `bot/20260514-forecast-dataset-zero-row-root-cause` / PR #25.

**Important qualification:** The external review audited older commit `2745d23a40274760f7d082529f6a849dc6ecd39f` and did not run local tests/CI. I therefore treated it as a forensic review to verify against current HEAD before merging. Verified findings below are current unless explicitly marked stale/partial.

**Safety boundary:** Advisory evidence repair only unless a later PR explicitly scopes runtime/canary safety. No live submit/cancel/replace, no signer/private-key path changes, no `/exchange` enablement, no canary/scale-up/deploy authorization. `execution_blocked=true`, `deploy_authorized=false`, live caps remain zero.

---

## Verdict on external review credibility

The review is **substantively credible** and should be merged, but not blindly.

### Confirmed current issues to merge

- **JSONL semantic coercion / non-finite evidence:** `JsonlStorage` still uses broad coercion such as `bool(row.get(...))` and `float(...)`, and JSONL append does not use `allow_nan=False`. This can turn string booleans and `NaN`/`Inf` into usable-looking evidence.
- **Paper-mode validation parity gap:** `execute_live_order` can return `paper_mode` before validating token/side/limit fields, so paper success can hide payloads that real submit would reject.
- **Missing pre-submit ledger as clean recovery:** missing runtime intent ledger currently returns empty recovery summary rather than a required-ledger blocker.
- **Runtime control plane requirement is not enforced at executor primitive level:** `run_cycle` and preflight have partial controls, but the lower-level real-submit executor contract is still conditional.
- **Empty allowlist is unrestricted at `safe_adapter` primitive level:** preflight/run-cycle partially mitigate, but `evaluate_live_order` itself treats `allowed_markets=()` as no allowlist restriction.
- **Hyperliquid future timestamps are not explicitly blocked:** stale checks can miss future timestamps.
- **Normalized order book accepts price exactly `1.0`:** live submit paths are stricter, but normalized executable evidence should fail closed unless venue constraints explicitly allow it.
- **Schema drift defaults remain risky:** Polymarket client parser still defaults some critical booleans/numerics to clean-looking values; some ingestor blockers exist, but client-level schema-miss evidence is incomplete.
- **Duplicate token handling is partial:** ingestor detects duplicate `clob_token_ids`, but client/adapter/submitter paths still silently dedupe/overwrite in places.

### Partially stale or should be narrowed

- **Freshness optional:** true at `LiveSafetyConfig` primitive level, but current `run_cycle` real-submit path forces freshness and has tests. Keep as API hardening, not as an unresolved current run-cycle blocker.
- **Canary/live readiness:** the external review is right that canary/live are blocked, but those fixes should be a **separate runtime/canary safety gate PR**, not mixed into advisory evidence-chain implementation unless explicitly scoped.
- **CI not confirmed by reviewer:** local gates on this PR have been run and pass, but adding/confirming GitHub CI remains useful governance hardening.

---

## Merged central diagnosis

The system is a hardened observe/research pipeline, not a money-ready trading system.

There are now two independent blocker classes:

1. **Monetization evidence blockers** — exact equivalence, probability provenance, fee/cost provenance, quote freshness, strict replay, OOS profitability.
2. **Runtime/canary safety blockers** — runtime control plane, pre-submit ledger recovery, idempotency, allowlists, operational capability readiness, strict artifact/JSONL integrity.

The first track decides whether there is an exploitable edge. The second decides whether any future edge can be safely submitted. Both must pass before real money.

---

## Monetization mode decision

Default monetization mode for this roadmap is **advisory evidence discovery only**.

The first monetizable hypothesis to test is **taker/crossing opportunity detection in paper**, using executable quotes and after-cost replay. This does not authorize taker execution; it only defines the evidence shape.

Explicitly out of scope for this roadmap: maker quoting, inventory provision, queue-position alpha, semantic/rules trading without legal/resolution validation, and any live liquidity provision.

All candidate rows must eventually declare `execution_style`: `taker`, `maker`, or `unknown`. `unknown` fails closed. Maker rows remain advisory diagnostics only until a separate maker fill/queue/adverse-selection model exists.

---

## Falsification and no-profit outcomes

A valid successful outcome of this roadmap is: **no monetizable edge found**.

Required terminal outcomes: `blocked_insufficient_evidence`, `blocked_no_exact_equivalence`, `blocked_missing_probability`, `blocked_missing_fee_or_costs`, `blocked_no_fill_qualified_replay`, `falsified_no_positive_after_cost_edge`, and `candidate_positive_paper_only`.

The system must prefer explicit no-profit/falsification over optimistic incomplete evidence.

---

## Thesis coverage matrix

- **Current PR/system is foundation, not profitability proof**
  - Existing plan: covered.
  - External review: strongly confirms.
  - Merged response: preserve explicit “not monetizable yet” status; do not describe observe rows or forecast rows as profit proof.

- **Observe-only allowed with caveats**
  - Existing plan: covered via advisory-only safety boundary.
  - External review: observe wrapper is strong, but artifacts/readers can still mislead.
  - Merged response: keep observe running but harden no-overlap, freshness semantics, endpoint telemetry, and artifact/JSONL integrity.

- **No-data vs no-edge distinction**
  - Existing plan: partially covered in EV attribution.
  - External review: explicit warning.
  - Merged response: make this a cross-cutting acceptance rule for reports and rollups.

- **Exact cross-venue equivalence required**
  - Existing plan: strong.
  - External review: reinforces conservative EV behavior.
  - Merged response: Phase 2 remains critical; no title-similarity or taxonomy-only equivalence can satisfy EV gates.

- **Fee/cost/freshness/capacity must block when missing**
  - Existing plan: strong.
  - External review: strong and adds malformed field fixtures.
  - Merged response: preserve missing/fallback fee blockers; add strict parsers and malformed cost fixtures.

- **Strict evidence readers/writers**
  - Existing plan: weak/not explicit.
  - External review: major new finding.
  - Merged response: add Phase 1 evidence integrity before semantic monetization repairs.

- **Paper simulation can hide invalid payloads**
  - Existing plan: not explicit.
  - External review: confirmed.
  - Merged response: paper remains diagnostic only until validation parity is fixed.

- **Runtime/canary safety**
  - Existing plan: deferred as separate readiness gate.
  - External review: detailed critical blockers.
  - Merged response: add explicit Phase 6 runtime/canary safety gate, separate PR only.

- **Secret scan / CI / docs safety**
  - Existing plan: generic audit gates.
  - External review: specific gaps.
  - Merged response: add Phase 7 governance hardening.

---

## Implementation progress

- Progress basis: 44 roadmap implementation tasks counted across Scope Guard, Phases 0-7, Python 3.14 compatibility governance, and Phase 5 readiness subsections.
- Complete: 44/44 (`100.0%`).
- Completed in current PR:
  - Task 1.1 — strict JSONL semantic parsers for decision-journal evidence.
  - Task 1.2 — JSONL writers reject non-finite numeric values before append.
  - Task 1.3 — corrupted/partial cycle artifact fixture suite with explicit skip reasons and duplicate-cycle fail-closed rollup evidence.
  - Task 1.4 — zero-EV/no-data vs no-edge taxonomy in profitability dashboard and observe analytics summaries.
  - Task 1.5 — paper-mode execution validates token, side, and limit-price payload shape before returning clean `paper_mode`.
  - Task 1.6 — Polymarket client parser exposes critical schema-miss counters for token IDs, outcomes/prices, accepting-order state, liquidity/volume, and update timestamps.
  - Task 1.7 — retention cleanup preserves artifacts referenced by complete cycle manifests, emits cleanup reports, and surfaces explicit lineage/manifest fields.
  - Task 1.8 — configured numeric evidence/risk knobs fail closed when present but malformed or non-finite.
  - Task 2.1 — Polymarket crypto price-binary rows infer canonical underlying/target/class only for narrow spot-threshold questions and leave ambiguous/non-spot markets unfilled.
  - Task 2.2 — exact settlement equivalence is based on canonical dimensions/source/evidence, not raw rules-prose equality or title/shared-event similarity.
  - Task 2.3 — side polarity must be known and compatible; unknown/opposite sides fail closed with explicit blockers.
  - Task 2.4 — cross-venue equivalence artifacts prefilter only known implausible coarse mismatches and expose `prefilter_blocker_counts`/diagnostic rows.
  - Task 2.5 — duplicate Polymarket CLOB token IDs surface as schema/quote blockers instead of silently deduping into executable evidence.
  - Task 3.1 — Hyperliquid probability diagnostics require explicit input provenance for spot, volatility, and clock inputs before becoming available.
  - Task 3.2 — diagnostic probability artifacts remain advisory-only/not-for-runtime and expose an explicit disabled runtime-policy bridge.
  - Task 3.3 — forecast probability zero-availability now reports unavailable reasons, family counts, strict advisory accepted/rejected segments, and scorecard sample counts.
  - Task 4.1 — cross-venue advisory rows now carry explicit fee bps/source/state/provenance reason and required fee-mechanics fields; configured fallback fees remain blocking.
  - Task 4.2 — malformed EV/cost inputs such as bool/NaN/Infinity/nonpositive capacity have regression fixtures and block explicitly instead of becoming zero-cost evidence.
  - Task 4.3 — cross-venue EV rollups preserve fee, freshness, capacity, non-exact, and non-positive after-cost blockers for zero-availability diagnosis.
  - Task 4.4 — execution replay rollups now classify opportunity lifecycle survival/closeout/resolution states and only count positive closeout/resolution PnL as monetizable.
  - Phase 5 non-zero coverage gates — paper monetization drilldown now requires explicit exact-equivalence, probability, fee, freshness, capacity, fill-qualified, and after-cost EV evidence counts.
  - Phase 5 observe-window blockers — paper drilldown remains blocked until explicit observe cycle/session thresholds and artifact-integrity checks pass.
  - Phase 5 market regime segmentation — paper monetization review now requires explicit liquidity, volatility, time-to-resolution, event-context, spread, freshness-risk, and venue-overlap segmentation, and blocks positive regimes with incomplete fee/freshness/capacity/fill/after-cost evidence.
  - Phase 5 alpha leaderboard controls — paper review now requires pre-registered segment definitions, holdout separation, frozen metrics, no post-hoc losing-row removal, all-tested-segment reporting, multiple-hypothesis warning, minimum samples, uncertainty intervals, OOS expiry/refresh, excluded-row notes, and positive holdout complete-evidence proof.
  - Phase 0.5 endpoint diagnostics — endpoint failure artifacts now include bounded, redacted actionable error samples alongside aggregate counters.
  - Task 6.1 — real canary/live paths that can use a real submitter now require a runtime control plane before any adapter submit path.
  - Task 6.2 — required pre-submit-intent recovery stores now fail closed with `pre_submit_intent_recovery_store_missing` before real submit.
  - Task 6.3 — recovery now detects same client order IDs with conflicting pre-submit intent fingerprints and blocks readiness.
  - Task 6.4 — pre-submit intent status rows now carry monotonic `status_sequence`; recovery blocks multiple unsequenced or non-contiguous statuses instead of trusting file order.
  - Task 6.5 — empty effective live/canary market allowlists now block as `market_allowlist_empty`.
  - Task 6.6 — duplicate retry against an unresolved/pending pre-submit intent now blocks as `submit_acceptance_uncertain` before a second submit attempt.
  - Task 6.7 — capability probe keeps declared adapter capability separate from operational readiness; disabled/partial runtime substrate remains non-operational.
  - Task 6.8 — pre-submit safety ledger paths must resolve under the configured runtime state directory unless an explicit audited override flag is set.
  - Task 6.9 — real-submit primitive paths now require freshness timestamps and block missing, invalid, stale, or future evidence before submit.
  - Task 7.1 — CI workflow now runs the local audit-gates script on pull requests.
  - Task 7.2 — secret scanning now detects provider keys, Bearer/JWT tokens, Polymarket credential JSON, and high-entropy secret assignments, with generated-output scan metadata.
  - Task 7.3 — operator docs now carry an explicit canary/live blocked-by-default banner.
  - Task 7.4 — live credential handling is split into a restricted appendix with redacted placeholders and preconditions.
  - Task 7.5 — Python 3.14 migration guardrails now keep 3.11 as baseline, add 3.12/3.13/3.14 CI coverage, and document no-artifact-deletion/no-schema-rewrite rollout rules.
- Still advisory-only: no live/canary/deploy authorization changes.

## Phase S: Scope guard and safety freeze

**Objective:** Keep this roadmap from turning an evidence repair PR into live trading work.

**Rules:**

- No live submit/cancel/replace.
- No signer/private-key path changes.
- No `/exchange` enablement.
- No canary/deploy/scale-up authorization.
- Runtime/canary work in this plan is blocker definition, test-only, or future separate PR unless explicitly authorized.
- Required counters for observe/paper smokes: `live_allowed=0`, `executions_submitted=0`, `live_submit_attempts_in_cycle=0`.

**Acceptance:** Every slice final report states whether it stayed advisory-only and whether any live-adjacent code was touched.

**PR separation rules:** Advisory evidence PRs may touch ingest, normalization, reporting, storage evidence validation, advisory tests, and docs. Advisory evidence PRs must not change live submit/cancel/replace behavior, signer/private-key handling, exchange enablement, canary authorization, or live risk caps. If advisory work must touch `src/live/*`, the PR description must label it `live-adjacent-test-or-validation-only` and include a reviewer checklist proving no submit path was enabled.

---

## Phase 0: Observe reliability and freshness truthfulness

### Task 0.1: Add no-overlap guard for observe cron

**Objective:** Prevent overlapping wide observe runs and stale-lock churn.

**Files:**

- Modify: `/root/.hermes/scripts/ai_screener_observe_only.sh` or `deploy/scripts/observe-only-cycle.sh`.
- Test: shell smoke + watchdog run.

**Acceptance:** Repeated manual cron triggers do not start concurrent `src.run_cycle`; busy runs exit 0 with `skipped_due_to_active_observe`.

### Task 0.2: Align run duration and cadence

**Objective:** Make wide observe p95 runtime compatible with schedule.

**Steps:**

1. Measure recent run durations from logs.
2. Either increase wide observe cadence to 60 minutes or reduce workload to p95 < 30 minutes.
3. Add explicit process-group timeout/cleanup if using shell timeout.

**Acceptance:** Normal wide observe is not killed mid-cycle by overlap/timeout.

### Task 0.3: Add process cleanup functional test

**Objective:** Prove observe wrapper kills child/grandchild processes cleanly.

**Files:**

- Add/modify: deploy/script tests if available.

**Acceptance:** TERM to wrapper leaves no orphan child/grandchild dummy processes.

### Task 0.4: Split quote freshness semantics and add future timestamp blockers

**Objective:** Distinguish collector fetch freshness, provider/book timestamps, and level/order timestamps.

**Files:**

- Modify: `src/ingest/polymarket_ingestor.py`.
- Modify: `src/ingest/hyperliquid_outcome_ingestor.py`.
- Modify if needed: `src/venues/polymarket_adapter.py`, `src/signals/cross_venue_outcome_arbitrage.py`.
- Tests: freshness tests for old level timestamp, stale fetch, and future timestamp.

**Acceptance:** Artifacts report whether stale/future evidence is collector-level, provider/book-level, or level/order-level; future Hyperliquid/Polymarket timestamps cannot become executable evidence.

### Task 0.5: Make endpoint errors actionable

**Objective:** Replace opaque endpoint error counts with structured sampled errors.

**Files:**

- Modify: `src/ingest/polymarket_ingestor.py`.
- Modify if needed: `src/clients/polymarket_client.py`.

**Acceptance:** `gamma_markets_keyset` and `get_book` failures include redacted exception/status samples while preserving aggregate counts.

---

## Phase 1: Evidence integrity and fail-closed readers/writers

This phase is promoted ahead of semantic monetization repair because downstream exactness/EV reports are only as trustworthy as their readers.

### Task 1.1: Strict JSONL semantic parsers

**Objective:** Prevent string booleans and non-finite numbers from becoming usable evidence.

**Files:**

- Modify: `src/storage.py`.
- Test: new `tests/test_storage_jsonl_integrity.py`.

**Required changes:**

- Add strict bool parser: reject `"false"`, `"0"`, arbitrary strings unless an explicit whitelist parser is intentionally used.
- Add finite float parser: reject `NaN`, `Infinity`, `-Infinity`, booleans, and malformed strings.
- Add strict int parser where IDs/counts are loaded.
- Invalid persisted evidence raises controlled `JsonlStorageError` or explicit blocker; it must not zero-fill silently.

**Acceptance:** Fixtures with `{"live_allowed":"false"}`, `{"ev":"NaN"}`, `{"capacity_notional":"Infinity"}` fail closed.

### Task 1.2: Disable NaN JSON writes

**Objective:** Stop new artifacts/JSONL from serializing non-standard NaN/Inf values.

**Files:**

- Modify JSON/JSONL writer helpers in storage/artifact modules.

**Acceptance:** Attempts to save rows/artifacts with NaN raise a controlled error; existing tests remain green.

### Task 1.3: Corrupted artifact fixture suite

**Objective:** Ensure reports distinguish missing/corrupt evidence from no edge.

**Files:**

- Add: `tests/reporting/test_cycle_artifacts_corruption.py` or nearest existing reporting test.

**Fixtures:**

- Truncated JSON.
- Missing completion marker.
- Invalid bool/numeric fields.
- Duplicated cycle IDs.
- Partial write simulation.

**Acceptance:** Rollups either exit nonzero or emit explicit blockers/skipped artifact reasons; no corrupt artifact becomes a clean zero.

### Task 1.4: Preserve no-data vs no-edge everywhere

**Objective:** Prevent `0 EV available` from being reported as `0 edge`.

**Files:**

- Modify: `src/reporting/cycle_artifacts.py`, `src/reporting/observe_analytics.py`, relevant report generators.

**Acceptance:** Zero EV/report rows carry one of: `no_ev_rows`, `no_ev_available`, `evidence_incomplete`, `no_positive_after_cost`, or `true_no_edge_after_complete_evidence`.

**Required zero-EV reason taxonomy, in precedence order:** `artifact_invalid`, `market_data_missing`, `schema_invalid`, `settlement_not_exact`, `side_polarity_unknown`, `probability_unavailable`, `fee_missing_or_fallback`, `spread_missing_or_invalid`, `adverse_selection_missing_or_invalid`, `capacity_missing_or_nonpositive`, `quote_stale_or_future`, `fill_replay_unqualified`, `closeout_pnl_unavailable`, `after_cost_ev_nonpositive`, `true_no_edge_after_complete_evidence`.

Every zero-EV summary must carry exactly one primary reason plus optional secondary blockers.

### Task 1.5: Paper validation parity

**Objective:** Paper mode must validate payload shape before returning success.

**Files:**

- Modify: `src/live/polymarket_executor.py`.
- Test: `tests/live/test_polymarket_executor.py`.

**Acceptance:** Invalid paper request with missing token, invalid side, or missing limit price returns blockers such as `token_id_missing`, `trade_side_invalid`, `limit_price_required` instead of clean `paper_mode`.

### Task 1.6: Client schema-miss counters

**Objective:** Make parser defaults visible as missing/invalid evidence.

**Files:**

- Modify: `src/clients/polymarket_client.py` and/or ingestion telemetry.

**Acceptance:** Missing critical Polymarket fields produce schema-miss counters/blockers for token IDs, outcome names/prices, accepting-order state, liquidity/volume, and updated timestamps instead of only clean defaults.

### Task 1.7: Artifact retention and evidence manifest

**Objective:** Ensure evidence is retained long enough for audit but bounded enough for operations.

**Required:** retention policy by artifact class; immutable manifest for each observe window; hashes for included artifacts; cleanup report artifact; proof that cleanup never deletes artifacts referenced by accepted rollups; generated-output secret scan before archival/sharing.

**Lineage fields:** `artifact_hash_current_cycle`, `artifact_writer_manifest_verified`, `artifact_atomic_write_verified`, and `artifact_lineage_is_provenance_only`.

**Acceptance:** Retained windows can be replayed from manifest; cleanup emits `retention_cleanup_report.json`; missing retained artifacts referenced by manifest fail audit.

### Task 1.8: Strict numeric config parsing for evidence/risk knobs

**Objective:** Prevent malformed configured values from silently falling back to defaults.

Execution, allocation, threshold, fee, slippage, freshness, and calibration env vars must fail closed when present but malformed. Defaults are allowed only when env vars are absent.

**Acceptance:** Malformed configured values emit blockers such as `config_invalid_float`, `config_invalid_int`, `config_invalid_threshold`, or `config_invalid_fee_knob`.

---

## Phase 2: Cross-venue exact-equivalence repair

### Task 2.1: Polymarket crypto price-binary extraction

**Objective:** Populate canonical settlement fields from Polymarket question/rules/title when unambiguous.

**Files:**

- Modify: `src/venues/polymarket_adapter.py`.
- Test: `tests/venues/test_normalized_outcome_markets.py`.

**Acceptance:** Crypto price-binary Polymarket rows no longer universally lack `underlying` and `target_price`; path/barrier/ambiguous markets remain non-exact.

### Task 2.2: Canonical settlement-dimension exactness

**Objective:** Replace raw cross-venue prose equality with canonical settlement equality.

**Files:**

- Modify: `src/semantics/venue_equivalence.py`.
- Test: `tests/semantics/test_venue_equivalence.py`.

**Acceptance:** Different prose can be exact only when canonical terms match; oracle/source mismatch remains blocked.

### Task 2.3: Side/polarity blocker

**Objective:** Prevent false exact matches between opposite sides.

**Acceptance:** Exactness requires known side compatibility; unknown Hyperliquid side meaning fails closed with `side_polarity_unknown` or equivalent.

### Task 2.4: Plausible-pair prefilter and reason leaderboard

**Objective:** Reduce garbage cross-products while preserving diagnostics.

**Files:**

- Modify: `src/signals/cross_venue_matching.py`.

**Acceptance:** Artifacts contain `prefilter_blocker_counts`; classified pairs are plausible, and zero-exact outcomes become actionable.

### Task 2.5: Duplicate token blockers across remaining paths

**Objective:** Close duplicate-token gaps outside the ingestor path.

**Files:**

- Modify: `src/clients/polymarket_client.py`.
- Modify: `src/venues/polymarket_adapter.py`.
- Modify if needed: `src/live/polymarket_submitter.py`.

**Acceptance:** Duplicate token IDs cannot be silently deduped/overwritten in evidence or submit-adjacent paths.

---

## Phase 3: Probability availability with provenance

### Task 3.1: Hyperliquid probability input resolver

**Objective:** Make Hyperliquid binary probability available only with auditable spot/vol/time inputs.

**Files:**

- Modify: `src/run_cycle.py`.
- Modify: `src/reporting/hyperliquid_probability_artifacts.py`.
- Modify if needed: `src/forecast/hyperliquid_binary_price_model.py`.

**Acceptance:** `available_count` becomes nonzero only with provenance fields: `spot_price_source`, `annualized_volatility_source`, `now_ts_utc_source`; otherwise unavailable reasons remain explicit.

### Task 3.2: Keep diagnostic probability out of runtime policy

**Objective:** Prevent Hyperliquid probability from silently becoming coordinator `forecast_probability`.

**Acceptance:** Promotions/runtime decisions unchanged; probability diagnostics remain `advisory_only` and `not_for_runtime_policy`.

### Task 3.3: Forecast probability rejection diagnostics

**Objective:** Make `advisory_forecast_probability_available_count=0` actionable.

**Acceptance:** Reports show unavailable reason counts, accepted/rejected scorecard segments, and sample counts by family/horizon.

---

## Phase 4: Fee/cost provenance and after-cost EV readiness

### Task 4.1: Fee provenance resolver

**Objective:** Resolve fee state/source explicitly without treating unknown/fallback fees as free trading.

**Files:**

- Modify: `src/run_cycle.py`.
- Modify: `src/signals/cross_venue_outcome_arbitrage.py`.

**Acceptance:** Rows include `fee_bps`, `fee_source`, `fee_state`, `fee_provenance_ready`, and `fee_provenance_reason`; missing/fallback fees remain blocking.

**Required fee mechanics fields:** `venue`, `fee_schedule_id`, `fee_side` (`maker`, `taker`, or `unknown`), `fee_formula`, `fee_currency`, `fee_rounding_mode`, `fee_minimum`, `settlement_fee`, `redemption_fee`, `gas_or_chain_cost_estimate`, `withdrawal_or_transfer_cost_if_applicable`, `rebate_bps`, `fee_source_url_or_artifact`, and `fee_last_verified_at`.

Unknown, stale, fallback, or flat-placeholder fees block EV with `fee_missing_or_fallback`.

### Task 4.2: Malformed cost fixture tests

**Objective:** Keep spread/slippage/adverse-selection/capacity evidence strict.

**Fixtures:**

- `spread_bps=""`, `"NaN"`, bool.
- adverse-selection negative/bool/NaN.
- capacity missing/NaN/Infinity/overstated by shallow one-sided book.

**Acceptance:** Invalid or missing cost inputs produce explicit blockers, not zero costs.

### Task 4.3: EV blocker attribution rollups

**Objective:** Make `ev_available_count=0` explainable by precedence.

**Acceptance:** Rollups separate non-exact, missing fee, stale/future quote, missing capacity, and non-positive after-cost edge.

### Task 4.4: Opportunity lifecycle survival and closeout/resolution PnL

**Objective:** Prove candidate opportunities survive beyond signal timestamp.

Each candidate must track signal timestamp, executable entry quote, fill-qualified notional, quote survival duration, markout at configured horizons, closeout quote availability, estimated closeout PnL after fees, resolution/settlement PnL when applicable, and unresolved/open exposure state.

Required statuses: `entry_not_executable`, `entry_executable_but_ev_evaporated`, `survived_to_markout`, `closeout_available`, `closeout_unavailable`, `resolved_positive_after_cost`, and `resolved_nonpositive_after_cost`.

**Acceptance:** No opportunity can be called monetizable unless it has positive after-cost PnL through closeout or resolution evidence.

---

## Phase 5: Focused paper monetization drilldown

**Objective:** Only after Phases 0–4 pass, rank narrow paper-only segments.

**Rules:**

- Advisory/paper-only.
- At most 1–2 focused segments.
- Require exact settlement equivalence, probability provenance, fee/cost provenance, fresh quotes, fill-qualified replay rows, markout eligibility, and no artifact-integrity blockers.
- If no edge exists, report exact blocker ladder.

**Acceptance:** Any `positive_watch` or paper-canary candidate is grounded in complete evidence; otherwise the report explicitly says which blocker prevents monetization.

### Non-zero evidence coverage gates

A phase cannot be considered monetization-ready unless it produces nonzero complete evidence at every upstream gate: `exact_equivalence_count > 0`, `probability_provenance_ready_count > 0`, `fee_provenance_ready_count > 0`, `fresh_quote_count > 0`, `capacity_ready_count > 0`, `fill_qualified_replay_count > 0`, and `after_cost_ev_ready_count > 0`.

If any required count is zero, the result is `blocked_no_coverage`, not `no_edge`.

### Minimum observe-window thresholds

Before paper monetization drilldown: at least 7 calendar days of observe evidence, at least 3 distinct market sessions or event cycles, at least configured `MIN_COMPLETE_EV_ROWS` complete exact-equivalence candidates, at least configured `MIN_FILL_QUALIFIED_REPLAY_ROWS` fill-qualified replay rows, no artifact-integrity blockers in the sampled window, and no missing freshness/fee/capacity fields in accepted rows.

If thresholds are not met, outcome is `insufficient_observe_window`, not `no_edge`.

### Market regime segmentation

Paper monetization reports must segment results by high/medium/low liquidity, high/medium/low volatility, near-resolution vs far-from-resolution, major-news/event vs quiet periods, wide-spread vs tight-spread books, high-staleness-risk vs normal freshness, and venue overlap class.

An alpha candidate must not be promoted if profitability exists only in a regime with incomplete fees, stale quotes, insufficient capacity, or unqualified fills.

### Alpha leaderboard anti-self-deception rules

Any alpha leaderboard must enforce pre-registered segment definitions, train/observe vs holdout/OOS separation, frozen metrics before evaluation, no removal of losing rows after inspection, all tested segments reported, multiple-hypothesis warnings, minimum sample size per segment, confidence intervals or bootstrap uncertainty, expiry/refresh on new OOS windows, and manual notes for every excluded row.

A candidate cannot be promoted from leaderboard to canary discussion unless it remains positive after costs on a held-out window with complete evidence.

---

## Phase 6: Runtime/canary safety gate — separate PR only

This phase is required before any future tiny-live-canary discussion. It should not be hidden inside advisory evidence work.

### Task 6.1: Real canary/live requires runtime control plane by default

**Files:**

- Modify: `src/live/polymarket_executor.py`.
- Test: `tests/live/test_polymarket_executor.py::test_real_canary_requires_runtime_control_plane_by_default`.

**Acceptance:** `mode="live_canary"`, `dry_run=False`, no runtime control plane → blocked before submitter call.

### Task 6.2: Missing required pre-submit ledger blocks recovery

**Files:**

- Modify: `src/live/runtime_control_plane.py`.

**Acceptance:** Missing ledger in real-submit readiness emits `pre_submit_intent_recovery_store_missing`.

### Task 6.3: Recovery conflict validation

**Objective:** Recovery must detect same client order ID with conflicting fingerprints.

**Acceptance:** Blocker `pre_submit_intent_recovery_conflicting_fingerprints` or equivalent.

### Task 6.4: Ledger status sequencing

**Objective:** Avoid trusting file order alone for runtime status.

**Acceptance:** Ambiguous/out-of-order status rows block recovery unless sequence/timestamp/run identity proves ordering.

### Task 6.5: Empty allowlist blocks live/canary

**Files:**

- Modify: `src/live/safe_adapter.py` and/or config layer.

**Acceptance:** Empty effective allowlist blocks real live/canary unless a same-cycle validated dynamic allowlist artifact exists.

### Task 6.6: Accepted-timeout idempotency

**Objective:** No duplicate submit after ambiguous accepted-but-timeout outcome.

**Acceptance:** Fake client that accepts internally then raises timeout cannot be posted again until reconciliation proves safe; otherwise block `submit_acceptance_uncertain`.

### Task 6.7: Capability declared vs operationally ready

**Objective:** Prevent static adapter capability from being mistaken for readiness.

**Acceptance:** Probe reports both declared and operational readiness; disabled target runtime reports operational submit false.

### Task 6.8: Runtime ledger path boundary

**Objective:** Avoid accidental wrong mount/path for safety ledger.

**Acceptance:** Pre-submit ledger path must resolve under runtime state dir unless explicit override is set and reported.

### Task 6.9: Freshness required at live primitive level

**Objective:** Real-submit primitive APIs should not depend on caller config for freshness.

**Acceptance:** For `mode="live_canary"` and `dry_run=False`, missing, stale, or future timestamps block with `freshness_timestamp_missing`, `freshness_timestamp_stale`, or `freshness_timestamp_future` regardless of caller config.

---

## Future tiny canary rule

Runtime safety hardening and tiny canary authorization are separate PRs.

Sequence: advisory evidence PRs; runtime/canary safety gate PR; independent review of runtime safety evidence; separate tiny-canary proposal PR with no code hidden in prior advisory work.

Tiny canary PR must include explicit human authorization, max notional, market allowlist, kill-switch proof, runtime control plane proof, recovery ledger proof, accepted-timeout idempotency proof, cancel/reconcile proof, and rollback plan.

Until that PR is approved, `deploy_authorized=false` and live caps remain zero.

---

## Phase 7: CI, secret scanning, and operator docs hardening

### Task 7.1: Add/verify CI workflow

**Acceptance:** GitHub status exists for PRs and runs compileall, ruff, pytest, build/audit/secret scan as appropriate.

### Task 7.2: Expand secret scanning

**Acceptance:** Scanner catches OpenAI/Anthropic/provider keys, generic Bearer/JWT, Polymarket credential JSON, high-entropy candidates, and can scan artifact/log directories in explicit generated-output mode.

Generated-output secret scan must run before artifact archival and before sharing observe bundles. Retention cleanup reports must include scan scope, finding count, redaction status, archive path/hash, and deleted artifact count.

### Task 7.3: Canary/live docs blocked banner

**Acceptance:** Operator docs state that canary/live real submit is blocked until runtime control plane, recovery ledger, idempotency, economics, and CI gates pass.

### Task 7.4: Split live credential docs into restricted appendix

**Acceptance:** Default MVP ops docs remain observe/paper-first; credential instructions are segregated and carry blocked status.

### Task 7.5: Python 3.14 compatibility migration guardrails

**Acceptance:** CI runs the full local audit gates across Python 3.11, 3.12, 3.13, and 3.14 without allowed failures; migration docs require preserving Python 3.11 as baseline until operational rollout is proven, forbid artifact deletion/schema rewrite, and define rollback by interpreter pointer rather than data mutation.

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
AI_SCREENER_OBSERVE_MARKET_LIMIT=... deploy/scripts/observe-only-cycle.sh run
python -m src.reporting.monetization_report data/observe/artifacts --latest-n 8 --format json
python -m src.reporting.observe_health_watchdog --observe-storage-dir data/observe --exit-zero-on-alert
```

Required safety assertions:

- `live_allowed=0`.
- `executions_submitted=0`.
- `live_submit_attempts_in_cycle=0`.
- `executor_dry_run=true`.
- `executor_force_block=true`.
- `kill_switch=true`.
- no signer/private-key path touched.
- no `/exchange` enablement.

---

## Premortem

**Frame:** Six months from now this merged roadmap failed.

**Most likely failure:** The team implements visible monetization features while leaving evidence integrity and runtime safety primitives weak. Reports get nicer, but JSONL coercion, corrupt artifacts, paper validation gaps, or schema defaults still let bad evidence look clean.

**Most dangerous failure:** Exact/probability/fee/freshness gates are kept strict, but a later tiny-live PR assumes runtime safety is “already handled.” Missing ledger, optional runtime control plane, empty allowlist, or accepted-timeout idempotency then causes duplicate or unreconciled live orders.

**Hidden assumption:** That advisory evidence repair and runtime safety are one roadmap. They are related but separable. Mixing them in one PR risks either bloating the PR or smuggling live-adjacent changes into an evidence slice.

**Plan changes from premortem:**

- Inserted Phase 1 evidence integrity before cross-venue/probability/fee monetization work.
- Split runtime/canary safety into Phase 6, explicitly separate PR only.
- Added no-data vs no-edge as a cross-cutting acceptance criterion.
- Narrowed stale external claims where current code already has partial mitigations.
- Preserved current advisory-only scope while still making live blockers explicit.

**Pre-execution checklist:**

- [ ] Confirm current branch/PR and avoid direct main push.
- [ ] For each external-review finding, verify current code before implementation.
- [ ] Keep advisory evidence repair and runtime/canary safety as separate commits/PRs unless explicitly approved.
- [ ] Add RED tests for every fail-closed behavior changed.
- [ ] Run full local gates and audit gates before publishing.
- [ ] Run independent review for exactness, evidence integrity, or live-adjacent changes.

---

## Immediate next execution order

1. Implement Phase 0 observe no-overlap/cadence/freshness telemetry if operational noise is blocking collection.
2. Implement Phase 1 JSONL strictness + NaN write rejection + corrupted artifact fixtures.
3. Implement Phase 1 paper validation parity.
4. Implement Phase 2 exact-equivalence repair.
5. Implement Phase 3 probability provenance.
6. Implement Phase 4 fee/cost provenance.
7. Only then run Phase 5 focused paper monetization drilldown.
8. Treat Phase 6 runtime/canary safety as a separate PR before any real-money test.
