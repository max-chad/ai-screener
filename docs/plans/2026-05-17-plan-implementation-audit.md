# Plan implementation audit — monetization / trading readiness

Updated: 2026-05-17

## Scope

Audit current branch/PR implementation against the surviving active plans after cleaning the plan directory status:

- `docs/plans/2026-05-16-monetization-action-plan-and-local-ci.md`
- `docs/plans/2026-05-16-paper-pnl-lcb-and-hyperliquid-coverage-plan.md`
- `docs/plans/2026-05-16-trading-readiness-blocker-burndown.md`

Canonical baseline was checked from `origin/main`; current branch is PR #32:

- PR: https://github.com/max-chad/ai-screener/pull/32
- Branch: `bot/20260517-paper-pnl-lcb-proof`
- Audited HEAD before this doc cleanup: `614514e7c8fc0eaaa5422afc6aa6b454c3b53c3f`

## Premortem

Frame: six months from now this cleanup/audit failed.

Most likely failure: old plan files with stale PR #25/#31 headers were still treated as live instructions, causing the agent to repeat already-finished slices or report the wrong blocker.

Most dangerous failure: a doc cleanup overclaims “trading ready” because implementation packages exist, while the current observe artifacts still fail Paper PnL / LCB and tiny-live prep gates.

Plan changes from premortem:

- Keep old plans as provenance but add a registry that identifies the current canonical set.
- Audit implementation status from code and latest snapshot output, not from plan prose alone.
- Separate “package implemented” from “current artifact passes the package.”

## Implementation audit

### Implemented in current branch / PR #32

- Machine-readable trading-readiness burndown exists in `scripts/analyze_money_readiness_snapshot.py` as `trading_readiness_blocker_burndown`.
- Strict scorecard/FV promotion packages exist and sanitize paper/live/runtime flags false:
  - `single_venue_strict_fv_promotion_candidate_verification`
  - `single_venue_strict_fv_gate_promotion_package`
- Paper-only canary authorization package exists and remains non-authorizing:
  - `single_venue_paper_only_canary_authorization_package`
- Paper-only canary execution evidence package exists:
  - `paper_canary_execution_evidence_package`
  - latest audited snapshot has `row_count=5`, `authorized_plan_ready_count=5`, `submitted_order_count=0`, `live_submit_attempts=0`, `executions_submitted=0`.
  - the two-row historical execution artifact is now treated as insufficient for the current five-row paper canary plan and blocks with `paper_canary_execution_row_count_below_authorized_plan`; a fresh five-row attempt clears that batch-size blocker but remains blocked on incomplete executable order payloads.
- Paper-only canary authorization is aligned with downstream Paper PnL / LCB evidence:
  - shortlist review carries up to five offline-positive rows;
  - manual paper review boundary carries up to five shortlist rows forward;
  - requires at least five offline-positive candidates before the paper canary authorization package is ready;
  - prevents a two- or three-candidate advisory/execution package from being treated as enough to generate a batch that can never satisfy the five-row LCB/concentration review.
- Paper PnL / LCB review package exists and is fail-closed:
  - derives PnL from fill/markout fields rather than trusting asserted PnL;
  - requires minimum rows, positive mean, nonnegative median/LCB, drawdown cap, capacity p10 support, markout readiness;
  - blocks outlier / one-candidate / one-market / >60% sample concentration dependence.
- Tiny-live prep manifest package exists and is fail-closed:
  - requires paper-mode live-vs-shadow telemetry schema;
  - requires fresh quote evidence (`quote_age_seconds <= 300s`);
  - always keeps `ready_for_live_submit=false`.
- Capital/funding/live-submit boundary packages exist and remain non-authorizing:
  - `capital_prefunding_readiness_package`
  - `funding_approval_boundary_package`
  - `live_submit_approval_boundary_package`
- Hyperliquid coverage diagnostics are implemented enough to explain current narrow row count:
  - `hyperliquid_outcomes_seen`
  - `hyperliquid_outcomes_parse_failed`
  - `hyperliquid_outcomes_parse_success`
  - parse-failure reason counts/samples
  - reference-only all-mids summary (`all_mids_reference_only`, `all_mids_reference_key_count`)

### Implemented package, but current artifacts do not pass

`paper_canary_execution_evidence_package` exists and now covers the five-row authorized batch, but latest audited snapshot does **not** mark bounded paper evidence ready because executable order payloads are incomplete (`paper_order_payload_missing_or_incomplete`).

`paper_pnl_lcb_review_package` exists, but latest audited snapshot does **not** pass:

- `pnl_lcb_passed=false`
- blockers include:
  - `paper_pnl_sample_count_below_minimum`
  - `paper_pnl_rows_missing`
  - `paper_markout_window_missing`
  - `paper_pnl_mean_nonpositive`
  - `paper_pnl_median_negative`
  - `paper_pnl_lcb_negative`
  - `paper_drawdown_proxy_exceeds_cap`
  - `capacity_p10_below_intended_size`
  - `drawdown_capacity_divergence_review_missing`

`tiny_live_prep_manifest_package` exists, but latest audited snapshot does **not** pass:

- `operator_review_manifest_ready=false`
- `ready_for_live_submit=false`
- blockers include:
  - `paper_pnl_lcb_drawdown_capacity_divergence_review_missing`
  - `explicit_operator_review_approval_marker_missing`
  - `capacity_p10_below_intended_size`
  - `live_vs_shadow_divergence_telemetry_missing`
  - `paper_markout_window_missing`

`capital_prefunding_readiness_package` exists as a review package, but funding remains blocked:

- `pre_funding_review_package_ready=true`
- `ready_to_load_funds=false`
- blockers include paper PnL / LCB, tiny-live prep, and explicit funding approval.

### Still absent / intentionally deferred

- Passing paper PnL / LCB from real current paper evidence: absent.
- Separate explicit funding approval: absent.
- Manual funding transfer confirmation / funded balance observation: absent.
- Separate explicit live-submit approval: absent.
- Runtime/live policy bridge: intentionally absent.
- Live submit/cancel/replace/signing changes: intentionally absent.

## Current blocker truth

The old broad blocker burndown now shows early blockers cleared, but the stricter post-paper gates are still blocking. The effective next frontier is:

1. collect enough fresh paper rows to satisfy the minimum sample and concentration rules;
2. collect/derive markout, drawdown, capacity p10, and live-vs-shadow telemetry for those rows;
3. only then re-evaluate tiny-live prep as operator-review-only.

Do **not** interpret package existence as trading readiness.

## Plan compliance

- Cleanup/audit slice compliance: `100%`.
- Trading-readiness implementation compliance: high for package scaffolding and fail-closed boundaries, but current artifact readiness is still blocked.
- Money/live readiness: `0%` authorized; all live/funding/runtime execution flags remain false.

## Verification references

Commands used for this audit:

- `git status --short --branch`
- `gh pr view 32 --json ...`
- `git show origin/main:docs/plans/2026-05-16-monetization-action-plan-and-local-ci.md`
- `scripts/analyze_money_readiness_snapshot.py --pretty`
- targeted code searches for package builders and Hyperliquid coverage diagnostics

Latest snapshot safety flags observed during audit:

- `paper_execution_authorized=false`
- `live_execution_authorized=false`
- `ready_for_live_submit=false`
- `ready_to_load_funds=false`
- `runtime_policy_eligible=false`
- `runtime_policy_changed=false`
