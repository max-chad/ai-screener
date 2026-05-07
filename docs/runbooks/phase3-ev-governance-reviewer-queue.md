# Phase 3 EV governance reviewer queue

This runbook documents the Phase 3 expected-value reviewer queue emitted by the monetization operator report.

## Scope

- The queue is advisory/reporting-only.
- It is not runtime policy.
- It does not authorize live execution, policy promotion, CLOB submission, cancellation, or any exchange action.
- A `candidate_ev_governance` family only means "ready for human/advisory Phase 3 EV evidence review" after report gates pass.

## Required evidence before advisory EV review

A family must keep explicit evidence for all of the following before the queue can classify it as `ready_for_phase3_ev_review`:

- Net EV after costs is positive on aggregate and holdout evidence.
- Lower confidence bounds are positive on aggregate and holdout evidence.
- Forecast-quality evidence is complete:
  - Brier improvement versus baseline;
  - log-loss improvement versus baseline;
  - enough OOS forecast metric samples;
  - enough calibration buckets.
- Forecast evidence is out-of-sample/time ordered:
  - accepted split labels are exact normalized OOS/time-split tokens;
  - ordered train/evaluation cycle IDs must satisfy `evaluation_cycle_id > train_window_end_cycle_id`.
- Leakage checks are explicitly present and passed.
- Semantic and resolution ambiguity/risk vetoes are clear.
- Source artifacts keep explicit advisory-only and not-for-runtime-policy flags.
- Phase 3 governance status is already allowlist-review ready.

Missing evidence fails closed. Ambiguous strings such as `not_oos` or `no_holdout` do not satisfy OOS evidence.

## Reviewer queue fields

- `phase3_ev_reviewer_decision_rows`: one row per family with status, next action, grouped blockers, and evidence checklist booleans.
- `phase3_ev_reviewer_status_counts`: count of families per reviewer status.
- `phase3_ev_reviewer_blocker_group_counts`: count of families with blockers in each group.
- `phase3_ev_reviewer_next_action_counts`: count of recommended next actions.
- `phase3_ev_reviewer_top_blockers`: blocker/group/family-count rollup for prioritizing evidence repair.
- `phase3_ev_review_scope`: explicit non-runtime contract for the queue:
  - advisory-only;
  - not runtime policy;
  - human review required before any policy change;
  - no policy promotion authorization;
  - no live execution authorization;
  - no CLOB submission/cancellation authorization.
- `phase3_ev_reviewer_evidence_gap_counts`: fail-closed count of families missing each checklist item, including separate aggregate/holdout lower-confidence-bound gaps.
- `phase3_ev_reviewer_evidence_gap_matrix`: per-family list of missing checklist items for production-like artifact regression review. Families with any skipped source row from missing safety flags stay blocked even if other rows for the same family are valid. The markdown report renders the top rows as `family status missing=<gap,...>; repair before advisory EV review` so a reviewer can triage concrete repairs without reading raw JSON.
- `phase3_ev_wording_guardrail`: markdown-only reminder that no report section grants policy/live/promotion/CLOB authorization and positive EV-like signals still require the complete advisory evidence chain before review.
- `phase3_ev_reviewer_ready_family_count`: families ready for advisory Phase 3 EV evidence review only.
- `phase3_ev_reviewer_blocked_family_count`: families blocked before advisory EV review.
- `phase3_ev_reviewer_human_review_required_family_count`: families requiring human advisory review before any policy change.
- `phase3_ev_pre_phase4_readiness_summary`: advisory-only roadmap checkpoint before Phase 4 planning. It can say `ready_for_phase4_planning_review_only`, but it never authorizes Phase 4 execution, live trading, policy promotion, CLOB submission, or cancellation.

## Blocker groups

- `safety_flags`: advisory-only / not-for-runtime-policy evidence is missing or false.
- `semantic_resolution`: semantic ambiguity or resolution-risk veto is present.
- `oos_leakage`: OOS/time-split/leakage evidence is missing, invalid, or failed.
- `forecast_quality`: forecast metric, sample, or calibration evidence is incomplete or harmful.
- `ev`: net EV after costs, holdout, or confidence-bound evidence is insufficient or non-positive.
- `phase3_readiness`: Phase 3 governance status is missing or not allowlist-review ready.
- `other`: any uncategorized blocker.

## Status interpretation

- `ready_for_phase3_ev_review`: advisory human review candidate only; still not policy-ready or live-ready.
- `blocked_safety_flags`: repair advisory/runtime-policy safety flags before considering evidence.
- `blocked_semantic_resolution_risk`: resolve semantic/resolution ambiguity before EV review.
- `blocked_oos_or_leakage_evidence`: repair OOS/time-split/leakage evidence.
- `blocked_before_review`: repair forecast-quality or uncategorized blockers.
- `blocked_ev_evidence`: collect more net-EV-after-cost evidence.
- `blocked_phase3_readiness`: repair Phase 3 governance readiness evidence.
- `watch_collect_more_evidence`: positive EV watch only; collect more evidence, do not promote.
- `negative_or_decaying_do_not_promote`: keep deprioritized until new evidence changes the family state.
- `ready_for_phase4_planning_review_only`: Phase 3 evidence has no current reviewer blockers and may be discussed in a Phase 4 planning review only; still no execution authorization.
- `blocked_before_phase4_planning`: repair the listed Phase 3/readiness blockers before Phase 4 planning. Unsafe/missing Phase 3 advisory scope flags always block this checkpoint.

## Phase 3 closeout into Phase 4

PR #21 treats Phase 3 as closed for the current reporting/governance scope when:

- EV governance rows expose net EV after costs and fail closed on missing costs/forecast/OOS/leakage evidence.
- Reviewer queue statuses distinguish `ready_for_phase3_ev_review`, `human_review_required`, `blocked_before_phase3_ev_review`, and `negative_or_decaying_do_not_promote`.
- The pre-Phase-4 readiness audit stays blocked until reviewer diagnostics, evidence gaps, monetization readiness blockers, and runtime-gate/canary-manifest checks are clean.
- Phase 4 diagnostics are interpreted only as compare-only reporting; they never authorize promotion, CLOB submit/cancel, or live execution.

The first Phase 4 runbook is `docs/runbooks/phase4-ev-promotion-diagnostics.md`.

## Operator checklist

Before escalating a family beyond advisory review, verify from artifacts and report output:

- [ ] `phase3_ev_governance_advisory_only == true`
- [ ] `phase3_ev_governance_not_for_runtime_policy == true`
- [ ] `phase3_ev_reviewer_status_counts` contains the expected statuses.
- [ ] `phase3_ev_reviewer_top_blockers` is empty for the family under review.
- [ ] The family row evidence checklist is fully true.
- [ ] Runtime/live policy files were not changed by the reporting slice.
