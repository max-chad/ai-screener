# Paper PnL LCB and Hyperliquid Coverage Plan

> **Archived baseline:** This plan was originally written for PR #31 on `bot/20260516-monetization-local-ci-plan`. It remains a requirements/provenance document, not current branch routing and not an execution/funding authorization.

> Current implementation truth is audited in `2026-05-17-plan-implementation-audit.md`; stale PR #31 baseline references below are historical provenance, not current routing.
## Goal

Turn the current segment-level positive after-cost edge evidence into a reproducible paper-execution evidence chain, while separately explaining and fixing why Hyperliquid observe currently reports only two outcome rows.

## Current verified baseline

- Repo: `/opt/repos/ai-screener`
- PR: `#31` / `https://github.com/max-chad/ai-screener/pull/31`
- Branch: `bot/20260516-monetization-local-ci-plan`
- HEAD at this plan update: `91852d71ba1a775d5428a8e4252cef1e73248dbc`
- PR state: `CLEAN`; self-hosted CI check `local-audit-gates-python-system` is `SUCCESS`
- Strict FV gate: `ready=true`
- Current strict gate evidence:
  - `accepted_segment_count=2`
  - `strict_fv_ready_count=2`
  - `fair_value_available_count=2`
  - `after_cost_edge_available_count=2`
  - `positive_after_cost_edge_count=2`
  - `fresh_quote_candidate_count=10`
  - `fill_capacity_ready_count=10`
- Current blocker: `paper_canary_evidence_missing`
- Current required next action from snapshot: `materialize_executable_paper_order_payloads_before_canary_rerun`
- Funding/live remain blocked:
  - `ready_to_load_funds=false`
  - `trading_ready=false`
  - `runtime_policy_eligible=false`
  - `runtime_policy_changed=false`
  - `paper_execution_authorized=false` in readiness package output
  - `live_execution_authorized=false`

## What is proven vs not proven

### Proven enough for the next development slice

The script found two strict-FV positive after-cost candidates at the segment level:

- `semantic_resolution_risk_monitor@1`
- `semantic_resolution_risk_monitor@3`

These are accepted/offline-calibrated segment candidates with FV and positive after-cost evidence. They justify building a paper execution evidence pipeline.

### Not proven yet

The evidence is not yet proof of tradable profit. The current paper canary artifact explicitly blocked both rows before order-intent simulation because executable order fields are missing:

- `token_id`
- `side`
- `limit_price`

Therefore the current system has positive segment-level expectation, but not paper-fill proof, not PnL lower confidence bound, and not live-readiness.

## Hyperliquid rows: why only 2?

This is not because Hyperliquid as a venue is small. It is because our current Hyperliquid observe collector is intentionally narrow.

Verified current API observations:

- `outcomeMeta` returns `5` outcomes.
- Only one of those outcomes has the strict machine-readable description shape expected by our parser:
  - `class:priceBinary|underlying:BTC|expiry:20260517-0600|targetPrice:78985|period:1d`
- The other four current outcomes are not parsed as tradable binary outcome contracts by this code path:
  - `description: other`
  - `description: index:0`
  - `description: index:1`
  - `description: index:2`
- For the one parsed outcome, the ingestor expands two sides, so observe rows are exactly `2` (`side_0`, `side_1`).
- `allMids` currently returns hundreds of keys, but the code deliberately marks `allMids` as non-executable reference data because it may represent fallback/last-trade mids. It must not be promoted into executable evidence by itself.
- Latest Hyperliquid observe artifacts show `hyperliquid_outcomes_seen=5`, `hyperliquid_outcomes_parse_failed=4`, `hyperliquid_observe_rows=2`.

Conclusion: `Hyperliquid rows: 2` currently means “two executable-evidence rows derived from one parseable HIP-4 outcome,” not “Hyperliquid has only two markets.” The likely missing coverage is broader Hyperliquid market discovery beyond `outcomeMeta`, plus explicit safe handling of reference-only `allMids`/spot metadata.

## Development plan

### Slice 1: Paper order payload materialization

**Objective:** Convert shortlisted segment rows into executable paper order payloads without changing runtime/live authorization.

**Files likely touched:**

- `scripts/analyze_money_readiness_snapshot.py`
- `scripts/run_paper_only_canary.py`
- `tests/scripts/test_analyze_money_readiness_snapshot.py`
- `tests/scripts/test_run_paper_only_canary.py` or equivalent

**Steps:**

1. RED: add tests requiring each paper canary candidate row to include `token_id`, `side`, `limit_price`, `notional_usd`, `fair_value`, fee/slippage/adverse-selection inputs, and provenance.
2. GREEN: materialize payload fields only from rows that already passed strict FV + accepted scorecard + positive after-cost gates.
3. Enforce fail-closed sanitization: malformed upstream `paper_execution_authorized`, `live_execution_authorized`, `runtime_policy_eligible`, or `runtime_policy_changed` must still output false.
4. Verify that `run_paper_only_canary.py` no longer blocks on missing fields, but still submits zero live orders.
5. Run targeted pytest, then full repo gates before PR update.

**Acceptance:** `paper_order_payload_missing_or_incomplete` disappears, `executions_submitted=0`, `live_submit_attempts=0`, and all package-level live/runtime/funding flags remain false.

### Slice 2: Paper fill and PnL evidence artifact

**Objective:** Record a multi-row paper evidence artifact that can answer whether the edge survives simulated execution costs.

**Required row fields:**

- `segment`
- `candidate_key`
- `market_id` / `token_id`
- `side`
- `fair_value`
- `limit_price`
- `gross_edge_bps`
- `fee_bps`
- `slippage_bps`
- `adverse_selection_bps`
- `net_edge_bps`
- `capacity_notional_p10`
- `max_safe_order_size`
- simulated fill status/price/time
- markout observation fields
- stop-condition result

**Acceptance:** latest `paper-only-canary-execution-*.json` contains valid paper rows, no live submits, and no missing economic inputs.

### Slice 3: Paper PnL lower confidence bound package

**Objective:** Add a strict PnL review package before any funding/live discussion.

**Required aggregate gates:**

- `mean_paper_pnl > 0`
- `median_paper_pnl >= 0`
- `paper_pnl_lower_confidence_bound >= 0`
- drawdown proxy within cap
- capacity divergence within cap
- no one-off outlier dependence
- minimum sample count met

**Implementation details:**

1. RED: tests should fail if a single outlier makes aggregate PnL look good while median/LCB fail.
2. GREEN: add `paper_pnl_lcb_drawdown_capacity_divergence_review` to money-readiness snapshot.
3. Keep `capital_prefunding_readiness_package.ready_to_load_funds=false` unless this package passes and tiny-live prep exists.

**Acceptance:** funding blocker `paper_pnl_lcb_drawdown_capacity_divergence_review_missing` is replaced by either a pass/fail review with explicit metrics; live remains false either way.

### Slice 4: Hyperliquid coverage diagnostics

**Objective:** Make it obvious why Hyperliquid coverage is narrow and prevent us from confusing `outcomeMeta` coverage with venue-wide coverage.

**Files likely touched:**

- `src/ingest/hyperliquid_outcome_ingestor.py`
- `src/clients/hyperliquid_client.py`
- `src/run_cycle.py`
- `tests/ingest/test_hyperliquid_outcome_ingestor.py`
- `tests/clients/test_hyperliquid_client.py`
- relevant run-cycle/report tests

**Steps:**

1. Add explicit telemetry:
   - `hyperliquid_outcome_meta_outcomes_seen`
   - `hyperliquid_outcome_meta_parseable_outcome_count`
   - `hyperliquid_outcome_meta_unparseable_outcome_count`
   - `hyperliquid_reference_all_mids_key_count`
   - `hyperliquid_reference_spot_universe_count`
   - `hyperliquid_coverage_scope="outcomeMeta_parseable_binary_only"`
2. Record parse-failure examples with safe truncation, without promoting them to signals.
3. Add tests showing `5 outcomes -> 1 parseable -> 2 side rows` is expected under current parser.
4. Add docs/snapshot language that `allMids` is reference-only and not executable evidence.

**Acceptance:** dashboard/snapshot tells us exactly whether low row count is due to API universe, parser strictness, or executable-book blockers.

### Slice 5: Hyperliquid broader-market discovery spike

**Objective:** Determine whether we can safely expand Hyperliquid coverage beyond `outcomeMeta` without lying to ourselves about executable evidence.

**Approach:**

1. Inventory Hyperliquid public data sources we can call without credentials:
   - `outcomeMeta`
   - `allMids`
   - `spotMetaAndAssetCtxs`
   - `meta` / perpetual universe if relevant
   - per-coin `l2Book`
2. Classify each source:
   - executable orderbook evidence
   - reference-only price/mid evidence
   - identity/metadata only
3. Build a diagnostics-only artifact before any signal generation.
4. Only promote new rows to candidate evidence if they have strict identity, settlement semantics, and executable two-sided book evidence.

**Acceptance:** broader Hyperliquid universe is measured, but no new trading signals are generated until identity + executable evidence gates are explicit and reviewed.

### Slice 6: Tiny-live prep manifest only after paper evidence passes

**Objective:** Prepare but not authorize tiny-live.

**Required content:**

- CLOB capability probe results
- min-order-size and book checks
- inventory/sell blockers
- kill-switch and dry-run state
- one-shot submit caps
- max notional caps
- explicit user authorization placeholder

**Acceptance:** manifest exists, but `live_execution_authorized=false` until separate explicit approval.

## Premortem

**Frame:** 6 months from now this plan failed.

**Most likely failure:** We built a clean-looking paper PnL package from the same offline rows that created the edge, but did not prove executable fills against real book conditions. The system then passed because model/FV math was good, while actual fill/slippage/adverse selection killed the edge.

**Most dangerous failure:** Hyperliquid `allMids` or other broad reference data gets treated as executable evidence. Coverage looks much larger, confidence rises, and a later slice accidentally promotes reference-only mids into live/risk decisions.

**Hidden assumption:** The two current strict-FV segment candidates are representative enough to justify money-readiness after paper payload materialization. They are not; they only justify a bounded paper evidence experiment.

**Plan changes from premortem:**

- Paper PnL must require fill/markout evidence and LCB, not only positive FV minus modeled costs.
- Hyperliquid coverage expansion must be diagnostics-first; source type and executable-evidence status must be explicit in every artifact.
- Funding blockers must remain hard-coded false until paper LCB review and tiny-live prep manifest both exist.
- Tests must include adversarial outlier cases and malformed authorization flags.

**Pre-execution checklist:**

- [ ] Snapshot current strict gate and blocker burndown before editing.
- [ ] RED tests fail for missing payload fields and outlier-driven PnL pass.
- [ ] Hyperliquid low-row telemetry distinguishes API universe, parser strictness, and book blockers.
- [ ] No code path can turn `allMids` into executable evidence without a reviewed explicit gate.
- [ ] Full lint/test/build and bounded Codex xhigh review pass before PR update.

## Reporting format after implementation

Each implementation update should report:

- PR / branch / HEAD
- Plan compliance percent
- Current blocker ID
- Paper evidence status
- Hyperliquid coverage scope and counts
- Checks run
- Safety flags: paper/live/runtime/funding
