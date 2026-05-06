# Phase 4 EV promotion diagnostics — compare-only

This runbook covers the first Phase 4 slice shipped in PR #21.

## Roadmap position

- Phase 3 is the governance/evidence bridge: net EV after costs, OOS/time-split forecast quality, leakage checks, semantic/resolution risk, and reviewer blockers.
- Phase 4 starts only as **EV-based promotion diagnostics, compare-only**.
- This slice does **not** change current promotion, runtime, CLOB submission, CLOB cancellation, signer, wallet, or live-trading behavior.

## What the Phase 4 payload answers

The cycle artifact now emits `phase4_ev_*` fields that answer:

1. How many current `promote` decisions existed?
2. How many candidates had trusted EV-positive evidence after costs?
3. How many current promotes were EV-negative?
4. How many EV-positive candidates were not promoted by the current policy?
5. Which rows were ignored because EV evidence was missing, unavailable, or unsafe for policy use?

The key status field is `phase4_ev_status`:

- `phase4_compare_only_no_trusted_ev_evidence`: no trusted EV evidence exists yet; repair evidence before policy discussion.
- `phase4_compare_only_evidence_blocked`: trusted EV evidence exists, but at least one row has missing/unsafe EV evidence; repair `phase4_ev_blocker_counts` before alignment review.
- `phase4_compare_only_policy_ev_mismatch_detected`: current policy and trusted EV-positive set disagree; human review is needed before any policy change.
- `phase4_compare_only_policy_ev_aligned_for_review`: current policy and trusted EV-positive set align in this artifact, but this still authorizes only review.

## Safety contract

A row is trusted for Phase 4 EV comparison only when its `expected_value_diagnostics` has all of:

- `advisory_only=true`
- `compare_only=true`
- `not_for_runtime_policy=true`
- `probability_ev_available=true`
- finite `net_ev_bps`

The boolean flags must be literal booleans. Serialized strings such as `"true"`, integers such as `1`, or missing values fail closed as unsafe evidence rather than being trusted.

Rows missing those conditions fail closed into `phase4_ev_blocker_counts` and are not treated as EV-positive proof.

The payload always emits:

- `phase4_ev_compare_only_advisory_only=true`
- `phase4_ev_not_for_runtime_policy=true`
- `phase4_ev_promotion_policy_changed=false`
- `phase4_ev_live_execution_authorized=false`
- `phase4_ev_clob_submission_authorized=false`
- `phase4_ev_clob_cancellation_authorized=false`

## Fields

Count fields:

- `phase4_ev_trusted_ev_row_count`
- `phase4_ev_untrusted_or_missing_row_count`
- `phase4_ev_current_promotes`
- `phase4_ev_positive_candidates`
- `phase4_ev_overlap_count`
- `phase4_ev_current_promoted_ev_negative_count`
- `phase4_ev_positive_not_promoted_count`
- `phase4_ev_mismatch_count`

Map fields:

- `phase4_ev_blocker_counts`
- `phase4_ev_positive_family_counts`

Report-level summary fields:

- `phase4_ev_promotion_summary`: operator-facing nested summary rendered by the monetization report.
- `phase4_ev_promotion_summary_version`
- `phase4_ev_source_status_counts`
- `phase4_ev_reviewer_examples`: capped reviewer examples for the earliest cycles with evidence blockers or EV/policy mismatches.
- `phase4_ev_regression_fixture_summary`: compare-only coverage summary for the four deterministic evidence-alignment cases.
- `phase4_ev_artifact_rollup_summary`: cycle-artifact rollup closeout summary for stale/missing/malformed Phase 4 payload evidence.
- `phase4_ev_operator_closeout_*`: emitted `run_cycle` operator-closeout fields that mirror the compare-only Phase 4 status into blocked/review-only labels without granting runtime authority.
- `phase4_ev_roadmap_position=phase4_ev_compare_only_promotion_diagnostics`

## Monetization report section

`render_monetization_operator_report_markdown(...)` includes `Phase 4 EV promotion diagnostics:` after the pre-Phase-4 audit. The section renders:

- status and next action;
- trusted/untrusted EV counts;
- current-promote versus EV-positive overlap and mismatch counts;
- blocker counts and positive-family counts;
- reviewer examples with cycle ID, review focus, mismatch counts, blockers, and positive families;
- regression fixture coverage for aligned, evidence-blocked, mismatch, and no-trusted-EV cases, including `coverage_status`, `next_action`, and production-like Phase 4 cycle count;
- operator-closeout consistency status for stale/mismatched generated closeout fields, including checked-cycle count, issue counts, and reviewer examples;
- generated artifact snapshot status for real `run_cycle`-emitted artifacts rendered through CLI JSON/markdown snapshots;
- a scope line: `compare-only; advisory-only; not runtime policy; no promotion/live/CLOB authorization`;
- explicit false authorization flags for promotion, live execution, CLOB submit, and CLOB cancel.

If `phase4_ev_blocker_counts` is non-empty, the report status is `phase4_compare_only_evidence_blocked` even when some trusted EV rows exist. `phase4_ev_untrusted_or_missing_row_count > 0` is also treated as blocked; if a source artifact omits blocker details, the report synthesizes `untrusted_or_missing_ev_rows_present`. Source diagnostics must carry literal `phase4_ev_compare_only_advisory_only=true`, `phase4_ev_not_for_runtime_policy=true`, and false authorization flags, otherwise the report emits `phase4_ev_authorization_flags_unsafe`. This prevents a report from implying policy alignment while the EV evidence chain still has unsafe/missing rows.

## Regression fixture coverage

`phase4_ev_regression_fixture_summary` is a reviewer/regression closeout aid. It checks whether the report input contains deterministic examples for all four Phase 4 compare-only statuses:

- `phase4_compare_only_evidence_blocked`
- `phase4_compare_only_no_trusted_ev_evidence`
- `phase4_compare_only_policy_ev_aligned_for_review`
- `phase4_compare_only_policy_ev_mismatch_detected`

`coverage_complete=true` only means the report/test bundle exercises all four interpretation paths. It does not authorize promotion, runtime policy, live execution, CLOB submission, or CLOB cancellation. Missing cases keep `coverage_complete=false` and should be repaired before using the report as a regression closeout artifact.

For CLI/report snapshot regression, the same summary also emits:

- `coverage_status`: `phase4_ev_regression_fixture_coverage_complete` or `phase4_ev_regression_fixture_coverage_incomplete`.
- `next_action`: `continue_phase4_cli_snapshot_regression` when all four cases are present, otherwise `add_missing_phase4_regression_fixture_cases`.
- `production_like_cycle_count`: number of loaded `cycle-*.json` artifacts that actually contain `phase4_ev_*` diagnostics; legacy cycles are ignored for fixture coverage so old artifacts do not masquerade as Phase 4 closeout evidence.

The markdown line `regression_fixture_coverage` is intentionally stable for snapshot assertions and includes complete/status/next/production-like-cycle/missing/observed tokens. It is still compare-only and reporting-only.

## Artifact rollup closeout

`cycle_artifacts` also emits `phase4_ev_artifact_rollup_summary` when aggregating `cycle-*.json` windows. This summary is intentionally stricter than raw numeric totals:

- legacy artifacts with only zero/default Phase 4 optional counts are counted as `legacy_cycle_count` and do not masquerade as Phase 4 evidence;
- production-like Phase 4 artifacts must carry a source `phase4_ev_status` plus literal advisory/not-runtime flags and false authorization flags;
- if the source status disagrees with the rollup-classified status, the cycle is listed under `stale_status_by_cycle` and `invalid_fields_by_cycle`;
- stringy or missing scope flags produce `phase4_ev_source_scope_flags_unsafe`, and malformed stringy booleans are also surfaced by field name;
- missing source status produces `phase4_ev_source_status_missing`;
- a damaged payload that retains only current non-count Phase 4 text such as `phase4_ev_next_action` is still production-like and fails closed rather than being treated as legacy.

Any stale/missing/unsafe Phase 4 source evidence makes `evidence_complete=false` at the artifact-rollup layer. This is a regression/reporting guard only: it does not authorize promotion, runtime policy, live execution, CLOB submission, or CLOB cancellation.

## Emitted run-cycle operator closeout

`run_cycle` emits `phase4_ev_operator_closeout_*` alongside the compare-only Phase 4 diagnostics in every `cycle-*.json` artifact. These fields are a stable operator/reviewer closeout surface:

- no trusted EV evidence or evidence-blocked diagnostics -> `phase4_ev_operator_closeout_blocked`;
- policy/EV mismatch -> `phase4_ev_operator_closeout_review_required`;
- policy/EV aligned -> `phase4_ev_operator_closeout_human_review_only`;
- missing or unknown source status -> blocked with a repair `next_action`.

The closeout fields are deliberately redundant with the source Phase 4 status so downstream rollups and reports can detect stale/malformed emissions. They always include explicit non-authorization flags:

- `phase4_ev_operator_closeout_runtime_policy_changed=false`
- `phase4_ev_operator_closeout_live_execution_authorized=false`
- `phase4_ev_operator_closeout_clob_submission_authorized=false`
- `phase4_ev_operator_closeout_clob_cancellation_authorized=false`

These fields are not policy gates and do not change live execution behavior. They are reporting-only breadcrumbs for comparing freshly emitted artifacts with artifact rollups and monetization reports.

## Report/rollup consistency closeout

The monetization report nests `operator_closeout_consistency_summary` under `phase4_ev_promotion_summary`. This summary compares each source cycle's `phase4_ev_status` with its emitted `phase4_ev_operator_closeout_*` fields and fails closed when the generated closeout is missing, stale, or malformed. Any source payload with `phase4_ev_*` keys is checked, including partial payloads that only have blocker counts, next-action text, or scope flags.

Fail-closed report-level issues include:

- `phase4_ev_operator_closeout_source_status_missing`
- `phase4_ev_operator_closeout_source_status_mismatch`
- `phase4_ev_operator_closeout_status_missing`
- `phase4_ev_operator_closeout_status_mismatch`
- `phase4_ev_operator_closeout_missing`
- `phase4_ev_operator_closeout_next_action_missing`
- `phase4_ev_operator_closeout_next_action_mismatch`
- `phase4_ev_operator_closeout_authorization_flags_unsafe`

If any issue is present, `phase4_ev_promotion_summary.status` becomes `phase4_compare_only_evidence_blocked`, `phase4_ev_blocker_counts.phase4_ev_operator_closeout_inconsistent` is incremented, and the report `next_action` becomes `repair_phase4_operator_closeout_emission_before_report_review`. This prevents a stale emitted closeout from making an aggregate report look aligned for review.

A clean consistency summary has `status=phase4_ev_operator_closeout_consistent`. That still means only “the emitted closeout matches the compare-only diagnostic status”; it does not authorize promotion, live execution, runtime policy changes, CLOB submission, or CLOB cancellation.

## Generated artifact snapshot regression

The monetization report also nests `generated_artifact_snapshot_summary` under `phase4_ev_promotion_summary` and flattens it as `phase4_ev_generated_artifact_snapshot_summary` in JSON output. This summary is intentionally derived from actual `cycle-*.json` artifacts loaded by the CLI, not synthetic in-memory rows.

Snapshot fields include:

- `status`: `phase4_ev_generated_artifact_snapshot_consistent` or `phase4_ev_generated_artifact_snapshot_repair_required`;
- `generated_cycle_count`, `consistent_generated_cycle_count`, and `inconsistent_generated_cycle_count`;
- `latest_cycle_id`, `latest_phase4_ev_status`, and `latest_operator_closeout_status`;
- `issue_counts` copied from the generated-artifact-only operator-closeout consistency checker, plus `phase4_ev_generated_artifact_phase4_payload_missing` when a real artifact lacks Phase 4 EV payload fields;
- explicit false promotion/live/CLOB authorization flags.

The markdown report renders the stable line `generated_artifact_snapshot`. A clean snapshot only confirms that freshly emitted artifacts survive CLI JSON/markdown rendering without losing Phase 4 closeout evidence. It is still compare-only/advisory-only and does not authorize runtime policy, promotion, live execution, CLOB submission, or CLOB cancellation.

## Final Phase 4 closeout audit

The final compare-only Phase 4 packaging emits `phase4_ev_phase_closeout_audit_summary` in JSON and nests the same payload under `phase4_ev_promotion_summary.phase_closeout_audit_summary`. It is an instrumentation closeout checklist, not an economic-readiness claim.

Closeout is complete only when all of these reporting checks are clean:

- deterministic regression fixture coverage for all four Phase 4 interpretation paths;
- generated operator closeout fields are consistent with source `phase4_ev_status` values;
- the generated-artifact-only snapshot is consistent;
- forbidden readiness wording is absent from the report surface;
- promotion/live/CLOB authorization flags remain explicitly false.

A complete closeout sets `status=phase4_ev_phase_closeout_complete_for_observe_only_collection` and `observe_only_collection_allowed=true`. This means only that it is safe to collect more paper/observe-only evidence with the existing collector safety contract: dry-run, force-block, kill-switch, no live submit. It does **not** mean the system is ready for policy promotion, live canary, CLOB submit, or CLOB cancel. Any future live/canary step needs a separate execution-readiness review and PR.

If any closeout check fails, the status is `phase4_ev_phase_closeout_blocked`, `observe_only_collection_allowed=false`, and `remaining_blocker_counts` names the reporting artifact that must be repaired before making Phase 4 closeout claims.

## Phase 3 closeout checklist before interpreting Phase 4

Treat Phase 4 diagnostics as meaningful only after Phase 3 evidence is clean enough for review:

- Phase 3 EV scope flags are advisory-only and not runtime-policy.
- Reviewer diagnostics are present.
- At least one family is ready for Phase 3 EV review.
- Evidence gap counts are zero or explicitly understood.
- No blocked families are being interpreted as Phase 4 candidates.
- Monetization readiness blockers are absent or explicitly acknowledged.

If any of the above fails, the pre-Phase-4 readiness audit should remain blocked and Phase 4 output is a debugging aid only.

## Operator interpretation

- Positive `phase4_ev_mismatch_count` means “review current policy versus EV evidence,” not “change policy automatically.”
- Positive `phase4_ev_positive_candidates` means “candidate set for human review,” not “actionable alpha.”
- Non-empty `phase4_ev_blocker_counts` means the EV proof chain is incomplete.
- `phase4_ev_reviewer_examples` are capped debugging examples only: use them to select cycles/families for review, not to authorize promotion.
- No `phase4_ev_*` field may be wired into runtime policy without a later explicit execution-readiness PR and risk review.
