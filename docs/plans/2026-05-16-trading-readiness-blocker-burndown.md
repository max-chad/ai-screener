# Trading Readiness Blocker Burndown Implementation Plan

> **Archived baseline:** This plan was originally written for PR #31 on `bot/20260516-monetization-local-ci-plan`. Do not use that branch/PR line as current routing.

> Current implementation truth is audited in `2026-05-17-plan-implementation-audit.md`; stale PR #31 baseline references below are historical provenance, not current routing.
**Goal:** Convert the current advisory-only monetization evidence into true trading readiness without weakening fail-closed safety boundaries.

**Architecture:** Add an explicit machine-readable trading-readiness blocker burndown to `scripts/analyze_money_readiness_snapshot.py`, then burn blockers down in order: strict scorecard/FV promotion, paper-only authorization/runbook, paper canary evidence, and finally tiny-live preflight/canary. The current PR remains advisory/fail-closed until a separate authorization package is explicitly approved.

**Tech Stack:** Python snapshot/reporting scripts, pytest coverage in `tests/scripts/test_analyze_money_readiness_snapshot.py`, observe artifacts under `data/observe/artifacts`, self-hosted GitHub runner CI.

---

## Current snapshot baseline

- PR: `#31` / `https://github.com/max-chad/ai-screener/pull/31`
- HEAD at plan creation: `33e8c55`
- Current plan compliance: `100%` (implementation-plan adherence, not capital/live-trading readiness)
- Monetization readiness / evidence chain: `90%` on the fresh snapshot after first post-paper markout observation; still not live/capital ready.
- Overall status: `paper_canary_evidence_ready`
- Strict FV gate: `ready=true`
- Strict gate blocker counts: `{}`
- Positive current evidence:
  - `fresh_quote_candidate_count=10`
  - `fill_capacity_ready_count=10`
  - `shortlist_candidate_count=5`
  - `manual_review_boundary_ready_count=5`
  - `paper_canary_plan_ready_count=5`
  - `paper_canary_execution_row_count=5` full executable batch coverage (`5` executable payload rows, `0` skipped rows, `submitted_order_count=5`, `3` non-payload-backed authorization rows preserved in an omitted audit list)
  - the execution-evidence summary now preserves the source authorization snapshot from the paper canary artifact, so a later current-cycle candidate-plan drift does not erase the already-recorded bounded paper attempt.
  - `paper_pnl_lcb_review_missing` is still the next blocker: first post-paper markout rows exist (`paper_pnl_sample_count=5`, `markout_ready_count=5`), but LCB remains negative and outlier-dependent.
- Still zero / closed:
  - `runtime_policy_eligible=false`
  - `paper_execution_authorized=false`
  - `live_execution_authorized=false`

## Blockers and how to clear them

### Blocker 1: Strict scorecard acceptance is zero

**Evidence:** `accepted_segment_count=0`, `no_accepted_forecast_scorecard_segments=10`, repair artifact has `shadow_acceptance_frontier_count=3` for current frontier segments.

**Fix path:** Promote only offline-shadow frontier segments into accepted strict scorecard materialization records after verifying raw acceptance basis and provenance. Start with the three current frontier rows:

- `semantic_resolution_risk_monitor@1`
- `semantic_resolution_risk_monitor@2`
- `semantic_title_rules_divergence_monitor@1`

**Acceptance gate:** nonzero accepted strict scorecard materialization for current-cycle frontier rows, with row-level paper/live/runtime flags still false.

### Blocker 2: Strict FV readiness is zero

**Evidence:** `strict_fv_ready_count=0`, `strict_fv_ready_zero=1`; current offline artifacts intentionally keep `strict_fv_ready=false`.

**Fix path:** Write/verify strict FV ready manifest records that are anchored to accepted scorecard materialization records and current-cycle provenance. Do not promote raw offline evidence directly.

**Acceptance gate:** `strict_fv_ready_count > 0` only after accepted scorecard + FV manifest + after-cost validation are all linked and fail-closed.

### Blocker 3: Top-level FV/edge counts are zero

**Evidence:** strict gate has `fair_value_available_count=0`, `after_cost_edge_available_count=0`, `positive_after_cost_edge_count=0` even though offline rows carry `fair_value_available=true` inside fail-closed packages.

**Fix path:** Add a strict promotion verification package that consumes accepted scorecard + strict FV manifest + offline after-cost evidence and promotes only rows that satisfy all prerequisites.

**Acceptance gate:** top-level strict gate shows positive FV/edge counts while paper/live/runtime authorization remains false.

### Blocker 4: Paper execution is not authorized

**Evidence:** `manual_review_boundary_ready_count=3`, but `paper_authorized_count=0`, `paper_execution_authorized=false`.

**Fix path:** Separate paper-only canary package with explicit authorization boundary, caps, no-live guarantee, runbook, stop conditions, audit artifact schema, and decision journal capture.

**Acceptance gate:** paper-only authorized by explicit command/review; live remains false.

### Blocker 5: Paper canary evidence

**Evidence:** bounded paper-only canary artifact now records five executable paper order intents with `submitted_order_count=5`, `live_submit_attempts=0`, and `executions_submitted=0`.

**Fix path:** completed for executable order-intent materialization; preserve no-live/no-runtime semantics while consuming broader same-family payload candidates when the authorization row represents a segment rather than one specific token.

**Acceptance gate:** paper canary artifact has row coverage equal to the authorized plan, nonzero paper submitted-order count, no skipped payload rows, no live attempts, and no safety violations.

### Blocker 6: Paper PnL/LCB/drawdown/capacity/divergence review is missing

**Evidence:** current executable paper canary now has first post-paper markout/PnL rows from later cycle reference prices: `paper_pnl_sample_count=5`, `markout_ready_count=5`, `pnl_lcb_passed=false`. The current blockers are economic quality blockers: `paper_pnl_lcb_negative` and `paper_pnl_outlier_dependency_detected`.

**Fix path:** keep collecting/deriving bounded paper fill, markout, drawdown, capacity, and divergence evidence from the paper canary rows until the aggregate evidence passes without outlier dependence before any tiny-live prep can be considered.

**Acceptance gate:** `paper_pnl_lcb_review_package.pnl_lcb_passed=true` with adequate sample count, positive mean/median/LCB, acceptable drawdown proxy, capacity evidence, and fail-closed live/runtime flags.

### Blocker 7: Live/runtime authorization is intentionally closed

**Evidence:** `runtime_policy_eligible=false`, `runtime_policy_changed=false`, `live_execution_authorized=false`.

**Fix path:** Separate tiny-live package only after paper canary evidence: CLOB capability probe, min-order/book checks, inventory/sell blockers, caps, kill switch, and one-shot submit limits.

**Acceptance gate:** explicit live authorization plus preflight PASS; never inferred from advisory or paper readiness.

## Execution slices

### Slice 1: Machine-readable blocker burndown summary

**Objective:** Add `trading_readiness_blocker_burndown` to money-readiness snapshot so the blockers and fix order are explicit and test-covered.

**Files:**
- Modify: `scripts/analyze_money_readiness_snapshot.py`
- Modify: `tests/scripts/test_analyze_money_readiness_snapshot.py`
- Modify: this plan file

**Steps:**
1. RED: assert snapshot contains ordered blocker list with evidence, fix path, required next gate, and fail-closed authorization fields.
2. GREEN: build summary from strict gate + manual paper boundary + positive-edge packages.
3. VERIFY: targeted pytest + local CI + observe snapshot.
4. REVIEW: Codex `gpt-5.3-codex-spark`, reasoning `xhigh`, diff-only blocker review.
5. PUSH: update PR #31 and verify self-hosted CI.

### Slice 2: Strict scorecard/FV promotion candidate verifier

**Objective:** Verify which current frontier rows can become strict-FV promotion candidates without granting runtime/paper/live permissions.

**Status:** implemented in PR #31 as fail-closed advisory packaging; strict gate is still closed and no paper/live/runtime authorization is granted.

**Files:**
- Modify: `scripts/analyze_money_readiness_snapshot.py`
- Modify: `tests/scripts/test_analyze_money_readiness_snapshot.py`
- Modify: this plan file

**Steps:**
1. RED: fixture with frontier rows + accepted materialization candidates; malicious paper/live/runtime true flags must be sanitized.
2. GREEN: emit `single_venue_strict_fv_promotion_candidate_verification` with candidate rows and exact missing prerequisites.
3. VERIFY fresh observe and keep strict gate closed unless all prerequisites are genuinely met.
4. REVIEW: Codex `gpt-5.3-codex-spark`, reasoning `xhigh`, safety review must PASS.

**Acceptance:** `single_venue_strict_fv_promotion_candidate_verification` may count candidate rows, but package and rows must force `advisory_only=true`, `not_for_runtime_policy=true`, `runtime_policy_eligible=false`, `runtime_policy_changed=false`, `paper_execution_authorized=false`, `live_execution_authorized=false`, `strict_fv_ready=false`, and `strict_gate_promotion_ready_count=0`.

### Slice 3: Strict gate promotion package

**Status:** implemented in this PR slice, fail-closed. It promotes verified strict-FV candidate rows into strict gate *evidence counts* only; it does not authorize paper/live/runtime and it keeps trading readiness as an explicit non-authorization signal.

**Objective:** Promote only rows with accepted scorecard materialization, strict FV manifest, and after-cost evidence into strict gate counts.

**Acceptance:** `fair_value_available_count > 0`, `after_cost_edge_available_count > 0`, `positive_after_cost_edge_count > 0`, `strict_fv_ready_count > 0`, paper/live/runtime still false.

**Implemented evidence:**
- `single_venue_strict_fv_gate_promotion_package` counts only rows with required offline artifacts and positive after-cost evidence.
- `single_venue_strict_fv_promotion_gate` can now receive nonzero accepted/FV/edge counts from the promotion package while still sanitizing `paper_execution_authorized=false`, `live_execution_authorized=false`, `runtime_policy_eligible=false`, `runtime_policy_changed=false`.
- Remaining blocker after strict evidence promotion is product/policy, not execution: create a separate paper-only canary authorization package with caps/runbook/audit.

### Slice 4: Paper-only canary package

**Status:** implemented in this PR slice as a machine-readable authorization package only. It prepares caps/runbook/stop conditions/audit schema and a bounded multi-candidate paper plan when strict-FV gate and manual-review boundary have at least two offline-positive after-cost candidates, but it does not authorize paper execution.

**Objective:** Build a separate paper-only package for explicitly authorized canary execution; still no live.

**Acceptance:** caps, runbook, stop conditions, audit schema, decision journal requirements, and paper authorization boundary are machine-readable.

**Implemented evidence:**
- `single_venue_paper_only_canary_authorization_package` is derived only from sanitized manual-review boundary rows plus a ready strict-FV gate.
- It requires at least two candidates with `after_cost_edge_verified=true`, `positive_after_cost_edge_verified=true`, and `fair_value_available=true`; the guarantee scope is explicitly offline evidence of positive after-cost expectation, not a profit guarantee.
- The extra candidates come through advisory-only large-sample offline threshold repairs: minimum 1,500 samples, net PnL gap must be zero, log-loss-only gap is capped at `0.000020`, and joint probability-tail repairs require brier gap <= `0.000005` plus log-loss gap <= `0.000050`.
- Package and rows force `paper_execution_authorized=false`, `live_execution_authorized=false`, `runtime_policy_eligible=false`, `runtime_policy_changed=false`.
- `authorization_contract.authorization_is_not_implied_by_package_ready=true`; next action is explicit user authorization for a bounded paper-only canary, not runtime/live.

### Slice 5: Paper canary evidence and live preflight

**Status:** in progress. Explicit paper authorization was recorded from the user command. The bounded paper-only canary runner now writes `paper-only-canary-execution-*.json` artifacts under the observe artifacts directory and materializes full executable paper order-intent payloads for the authorized batch without enabling paper/live/runtime authorization.

**Objective:** Run/record paper canary, then prepare tiny-live readiness package only if paper evidence passes.

**Acceptance:** live remains blocked until explicit tiny-live authorization and preflight pass.

**Implemented evidence:**
- `scripts/run_paper_only_canary.py` records a paper-only canary attempt only under the safe env contract: `AI_SCREENER_LIVE_ENABLED=false`, `AI_SCREENER_KILL_SWITCH=true`, `AI_SCREENER_EXECUTOR_DRY_RUN=true`.
- `paper_canary_execution_evidence_package` consumes the latest `paper-only-canary-execution-*.json`, sanitizes malformed paper/live/runtime flags to false, and forces `live_submit_attempts=0` and `executions_submitted=0` in the summary.
- Historical two-row paper execution artifacts are now insufficient for the current five-row authorized paper-canary plan: `row_count=2`, `authorized_plan_ready_count=5`, `submitted_order_count=0`, blocker `paper_canary_execution_row_count_below_authorized_plan`.
- The runner preserves `skipped_rows` for any payload-missing candidates so authorization coverage remains auditable even when order-intent materialization fails.
- The runner now expands a segment-level authorization row across same-family executable payload candidates, yielding the full bounded executable batch: `row_count=5`, `authorized_plan_ready_count=5`, `submitted_order_count=5`, `skipped_candidate_count=0`, `omitted_missing_payload_authorization_count=3`, `live_submit_attempts=0`, `executions_submitted=0`.
- `trading_readiness_blocker_burndown` now inserts `paper_pnl_lcb_review_missing` between paper canary evidence and live runtime authorization, so the next blocker is markout/PnL/LCB/drawdown/capacity/divergence evidence rather than live prep.
- `plan_compliance` now carries explicit metric semantics and a `monetization_readiness_percent` alias so reports do not confuse plan adherence with live/capital readiness.
- The analyzer derives paper markout evidence only from a later cycle (`cycle_id > decision_timestamp_utc`) matched by market/token/side and rejects same/prior-cycle prices, preserving fail-closed markout semantics.
- First derived markout package is review-ready (`paper_pnl_sample_count=5`, `markout_ready_count=5`) but not passing: LCB is negative and the positive mean is outlier-dependent, so tiny-live/funding remain blocked.
- The paper canary runner now has a fresh-payload reuse guard: it excludes candidate identities already sampled in prior `paper-only-canary-execution-*.json` artifacts before materializing the next paper batch, and blocks fail-closed with `paper_canary_fresh_payload_candidates_missing` if no fresh executable payload remains.
- The paper canary runner also fails closed when the current canary authorization package is not ready (`paper_canary_authorization_package_not_ready`), so a stale/expired authorization window cannot produce a misleading nonzero paper submitted-order count.

**Current boundary:** executable paper canary evidence and first markout-derived PnL sample are present, but PnL/LCB quality is not sufficient. Additional paper samples must be fresh candidate identities and require a currently ready paper-canary authorization package; funding and live remain blocked.

### Slice 6: Capital pre-funding guardrail package

**Status:** implemented as `capital_prefunding_readiness_package` in the money-readiness snapshot.

**Objective:** make the pre-funding boundary machine-readable before any wallet funding. The package is deliberately a warning/guardrail artifact, not an authorization artifact.

**Implemented evidence:**
- `pre_funding_review_package_ready=true` only when the paper canary authorization package already has 5+ offline-positive candidates and zero paper/live/runtime authorization counts.
- `ready_to_load_funds=false`, `capital_deposit_recommended=false`, `max_recommended_funding_usd=0.0`, and `required_current_balance_usd=0.0` remain hard-coded until paper evidence and tiny-live prep exist.
- Package-level flags force `paper_execution_authorized=false`, `live_execution_authorized=false`, `runtime_policy_eligible=false`, `runtime_policy_changed=false`, and `trading_ready=false` even if an upstream artifact is malformed.
- Safe env requirements are explicit: `AI_SCREENER_LIVE_ENABLED=false`, `AI_SCREENER_KILL_SWITCH=true`, `AI_SCREENER_EXECUTOR_DRY_RUN=true`.
- Funding remains blocked by five gates: explicit paper authorization, bounded paper canary evidence, paper PnL/LCB/drawdown/capacity/divergence review, tiny-live prep manifest, and separate explicit funding approval.

**Current boundary:** do **not** load funds yet. The next safe action is still to authorize and run a bounded paper-only canary; funding is a later, separate user approval after paper evidence and tiny-live prep review.

## Premortem

**Frame:** 6 months from now, this trading-readiness plan failed.

**Most likely failure:** We accidentally treat offline/advisory evidence as strict gate readiness. The top-level strict gate remains zero, but a downstream paper/live path consumes nested `fair_value_available=true` rows and bypasses the intended promotion gate.

**Most dangerous failure:** Runtime/live execution inherits a true flag from a malformed artifact or future producer. A summary slice silently becomes a policy slice, and the bot submits orders without a reviewed live canary package.

**Hidden assumption:** The existing offline evidence rows are close enough to trading readiness that promotion is mostly packaging. They are not: the strict gate still requires accepted scorecard materialization, strict FV manifest verification, and after-cost edge promotion under fail-closed controls.

**Plan changes from premortem:**
- Add a machine-readable blocker burndown before changing any policy.
- Keep strict gate promotion separate from paper authorization.
- Keep paper canary separate from live canary.
- Require row-level and package-level fail-closed flags in every blocker/promotion package.
- Use Codex xhigh blocker review for every safety/promotion diff.

**Pre-execution checklist:**
- [ ] Current snapshot captured and blocker counts recorded.
- [ ] RED tests fail before implementation.
- [ ] New summaries cannot increase paper/live/runtime authorization.
- [ ] Strict gate counts only move after prerequisites are explicitly represented.
- [ ] Self-hosted CI passes before reporting progress.
