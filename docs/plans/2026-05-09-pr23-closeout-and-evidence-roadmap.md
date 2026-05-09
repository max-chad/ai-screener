# PR #23 closeout and evidence roadmap

Source: uploaded DOCX review `Да_ PR _23 доступен_ я его сверил.docx`, extracted and synthesized on 2026-05-09.

Target PR: https://github.com/max-chad/ai-screener/pull/23
Current reviewed code head: `211e73e4dd417df3d639b5e3ed4457406da87dc9`

## Verdict

PR #23 is directionally correct and materially improves fail-closed safety boundaries, but it should remain draft until a short closeout pass makes the evidence chain boring and self-consistent.

The immediate objective is not live/canary. It is to close review gaps in the existing draft PR, keep observe-only data collection running, and defer larger evidence/readiness completeness work to a follow-up PR after #23 is merge-ready.

## Current observe-only posture

Keep the autonomous wide observe job running in paper/dry-run/force-block/kill-switch mode.

Required invariants for every operational snapshot:

- `execution_mode == paper`
- `executor_dry_run == true`
- `live_allowed == 0`
- `live_submit_attempts_in_cycle == 0`
- `executions_submitted == 0`

Wide observe data is evidence triage only. It is not profit proof and not canary authorization while sample-quality/profitability calibration remain blocked or insufficient.

## PR #23 closeout plan

### Slice A: injected submitter pre-submit intent invariants

Problem: the executor-injected submitter path can persist a pending pre-submit intent before the submitter rejects an incomplete payload such as missing `limit_price`. That pollutes the durable ledger even though no external order was submitted.

Implementation:

- Validate minimum payload invariants before `_persist_pre_submit_intent()` on the injected submitter path.
- Block before intent persistence when `limit_price is None`.
- Block before intent persistence when `limit_price` is non-finite or outside `(0, 1)`.
- Preserve existing normalized token, side, notional, and `client_order_id` behavior.

Tests:

- missing `limit_price` does not create or append to the intent file;
- invalid `limit_price` does not create or append to the intent file;
- submitter is not called on these pre-submit blockers;
- returned reasons remain explicit (`limit_price_required`, `invalid_limit_price`, or equivalent existing blocker names).

Exit gate:

- targeted executor/submitter tests pass.

### Slice B: functional observe process-group cleanup regression

Problem: current script-level tests mostly prove that `setsid` and process-group kill strings exist. They do not prove that wrapper termination kills child/grandchild processes, and cleanup can miss grandchildren if the direct child exits first.

Implementation:

- Add a functional test around `deploy/scripts/observe-only-cycle.sh` using a fake Python/run-cycle command that spawns a long-lived grandchild.
- Terminate the wrapper and assert no child/grandchild process remains.
- If the test exposes a gap, persist the child process group id and kill that process group even when the direct child already exited.

Exit gate:

- deploy observe tests pass without orphaned processes.

### Slice C: docs/evidence synchronization

Problem: PR body, plan, and latest PR comment currently disagree about implemented slices, commit SHAs, and validation counts. For a safety PR, this is an evidence-chain issue, not cosmetic cleanup.

Implementation:

- Update PR body with current head SHA and latest validation evidence.
- Update `docs/plans/2026-05-08-forensic-safety-hardening.md` so completed slices are not listed as remaining.
- Replace placeholder `this commit` markers with real commit SHAs where possible.
- Keep true remaining work explicit: runtime control-plane recovery from durable intents, universal strict artifact row-count readers, full economic missing-data blockers across replay/EV/scorecards, numeric helper sweep, and client-level parser strictness where not yet covered.

Exit gate:

- docs diff is internally consistent and references actual SHAs/checks.

### Slice D: closeout validation and PR update

Run:

```bash
./scripts/lint.sh
./scripts/test.sh
./scripts/build.sh
git diff --check
python -m compileall -q src tests
```

Also run targeted tests for touched live/deploy paths and a safe observe-artifact sanity check proving zero live submits.

Update PR #23 with exact SHA, validation output, and remaining follow-up list. If GitHub checks remain absent, state that explicitly as `no remote checks configured/reported`; do not imply CI green.

### Slice E: durable pre-submit intent recovery into runtime control plane

Problem: after restart/reconnect, `pre_submit_intents.jsonl` can contain submitted-but-not-control-plane-recorded intents. If runtime control state starts empty, live/canary controls may lose visibility into unsettled orders.

Implementation:

- Add `RuntimeControlPlane.recover_pre_submit_intents(...)`.
- Replay durable `pre_submit_intent` plus latest `pre_submit_intent_status` rows.
- Recover submitted/non-terminal rows into active order state.
- Surface blockers for malformed rows, pending unresolved intents, and recovered orders that require reconciliation.
- Clear the recovered-order reconciliation blocker only after those recovered orders are terminally reconciled.
- Include `pre_submit_intent_recovery` counters in cycle artifacts.

Exit gate:

- runtime-control-plane unit tests pass;
- run-cycle artifact test proves recovery counters and readiness blockers are emitted.

### Slice F: strict replay artifact counters beyond Phase 3

Problem: Phase 3 governance already has strict source/generated row-count checks, but shadow execution replay readers/rollups/report summaries still need explicit source-counter visibility and strict-reader entrypoints so malformed source evidence cannot become optimistic report evidence.

Implementation:

- Add strict-schema row-count enforcement to shadow execution replay artifact loading.
- Keep default advisory rollups backward-compatible but expose `shadow_execution_replay_artifact_row_counter_mismatch`.
- Propagate the mismatch flag into monetization report as `execution_replay_oos_artifact_row_counter_mismatch`.
- Preserve fail-closed behavior: mismatches keep `evidence_complete=false` and add `artifact_row_counter_mismatch` to closeout blockers.
- Add CLI `--strict-schema` for replay rollups.

Exit gate:

- replay loader strict-mode test rejects declared/actual mismatches;
- replay rollup/report tests prove mismatch counters propagate and block closeout.

### Slice H: numeric parser and discovery-ranking boundary hardening

Problem: venue/client/discovery parser boundaries could accept booleans or non-finite values as optimistic numeric evidence: `True -> 1.0`, `inf` could dominate discovery ranking, and malformed outcome prices could become clean zero evidence.

Implementation:

- Reject non-finite/nonpositive Hyperliquid outcome `targetPrice` before normalized evidence construction.
- Drop non-finite Polymarket adapter target prices instead of carrying them into normalized outcome rows.
- Add strict finite/non-bool parsing for Polymarket market metadata, token outcome prices, and batch quote maps.
- Keep single quote endpoint non-finite values visible to the ingest layer so existing invalid-quote telemetry remains `invalid_quote_number` rather than being flattened to `schema_miss`.
- Treat non-finite/bool Gamma volumes as untrusted/zero in cheap and batch discovery rank keys so malformed volume cannot dominate probing.

Exit gate:

- venue/parser/client/ingest targeted tests pass;
- full lint/test/build/diff/compile gates pass.

### Slice G: EV economics completeness fail-closed sweep

Problem: probability EV rows could be marked available when price/probability/side were valid but fee, spread, adverse-selection, or capacity evidence was missing; those missing inputs could effectively become clean zero-cost/unbounded-capacity evidence in downstream scorecards.

Implementation:

- Add explicit EV economic input completeness fields: `economics_evidence_complete`, `economic_input_blockers`, `capacity_notional`, and `capacity_source`.
- Treat missing/fallback fee model, missing spread cost, missing adverse-selection cost, and missing/nonpositive capacity as EV unavailable blockers.
- Preserve explicit zero adverse-selection evidence (`adverse_selection_bps=0`) as complete evidence, distinct from missing evidence.
- Make Phase 3 EV governance skip rows with incomplete economics as `missing_economic_input_evidence`.
- Surface that blocker in reviewer rows, blocker groups, evidence checklist, gap counts, and gap matrix.

Exit gate:

- expected-value, Phase 3 EV governance, candidate evidence, monetization/reporting, cross-venue EV, and profitability targeted tests pass;
- full lint/test/build/diff/compile gates pass.

### Slice I: wide observe analysis sample

Problem: the closeout plan needed a concrete observe-only artifact readout for why `cross_venue_ev_available_count == 0`, without making profitability or readiness claims.

Implementation:

- Ran one explicit small observe-only sample from the PR branch with `market_limit=50`, `discovery_limit=500`, `book_probe_limit=50`.
- Verified wrapper preflight safety: paper mode, live disabled, dry-run, force-block, kill-switch.
- Wrote `docs/reports/2026-05-09-wide-observe-analysis.md`.
- Classified this sample's zero cross-venue EV as data-coverage blocked: Polymarket usable bundles were present, but `hyperliquid_rows == 0`, so no cross-venue/equivalence rows were produced.

Exit gate:

- report is checked into PR #23;
- no live submit attempts or executions occurred.

### Slice J: residual replay/report economics fail-closed sweep

Problem: after Slice G, residual paths could still treat missing cost evidence as usable report evidence: shadow execution replay accepted missing fees/slippage as zero-cost, Phase 3 accepted diagnostics where `economics_evidence_complete` was absent, and focused monetization summaries counted positive EV even when economic completeness was not explicit.

Implementation:

- Shadow execution replay now blocks rows with missing fee evidence and clears fill/markout eligibility.
- Legacy observation replay now blocks missing `fee_bps`/`spread_slippage_bps` before producing cost-adjusted markout evidence.
- Phase 3 EV governance requires `economics_evidence_complete is True` rather than only rejecting explicit `False`.
- Focused monetization/report summaries count positive/after-cost EV only with complete economics evidence and expose `economics_evidence_complete_count` / `missing_economics_evidence_count`.

Exit gate:

- replay, rollup, Phase 3 governance, monetization report targeted tests pass;
- full lint/test/build/diff/compile gates pass.

### Slice K: final review point economics/evidence corrections

Problem: a post-closeout audit found two remaining contradictions to the final review point: persisted legacy shadow observations could still normalize omitted fee/spread evidence to zero before replay, and shadow-observation candidate-distribution EV diagnostics still computed positive EV while adverse-selection economics were missing.

Implementation:

- Persisted shadow observation dict readers preserve missing `fees_bps` and `spread_slippage_bps` as missing evidence rather than defaulting to `0.0`.
- Replay now blocks persisted rows with omitted fee/spread fields before fill/markout eligibility.
- Shadow-observation candidate distribution diagnostics now require explicit fee, spread/slippage, adverse-selection, and capacity evidence before `probability_ev_available`, `total_probability_cost_bps`, `break_even_probability`, `probability_margin_bps`, `net_ev_bps`, or `positive_after_cost` are populated.
- Missing economics emits `economics_evidence_complete=false`, `missing_economic_input_evidence`, and field-level `economic_input_blockers` instead of optimistic zero-cost evidence.

Exit gate:

- regression tests for persisted replay rows and shadow-distribution EV diagnostics pass;
- full lint/test/build/diff/compile gates pass.

## Remaining in-PR closeout roadmap

We will keep finishing the DOCX-derived safety/readiness gaps in this PR, in pairs, while staying observe-only. Do not enable live/canary.

### Workstream 1: missing economics everywhere

Close missing fee/adverse-selection/capacity evidence across all relevant layers, not only structural fill stress reasons.

Completed in PR #23:

- persisted shadow observation replay preserves omitted fee/spread fields as missing evidence and blocks fill/markout eligibility;
- shadow-observation candidate-distribution EV diagnostics require explicit fee, spread/slippage, adverse-selection, and capacity evidence before positive/after-cost EV is populated;
- shadow execution replay missing fee/slippage blockers;
- expected value diagnostics explicit economics completeness;
- profitability scorecards already consume explicit cost evidence and remain blocked by incomplete scorecards;
- monetization/readiness summaries now separate complete vs missing economics evidence;
- Phase 3 governance bridge requires explicit complete economics.

Required behavior: missing cost/capacity/adverse-selection evidence must block readiness rather than becoming clean zero/default/infinite capacity.

### Workstream 2: strict artifact readers beyond Phase 3

Extend strict source/generated artifact row-count and malformed-row enforcement to replay artifacts, cycle rollups, report artifacts, and summary loaders.

Required behavior: declared/loaded/skipped counter mismatches and malformed evidence rows fail closed instead of silently producing optimistic evidence.

### Workstream 3: durable intent recovery into runtime control plane

Add recovery from `pre_submit_intents.jsonl` into runtime control plane state after restart/reconnect.

Required behavior: submitted-but-not-control-plane-recorded intents surface as recovery counters/blockers and cannot be invisible to live/canary control.

### Workstream 4: accumulated wide observe analysis

After 12-24 hours of observe-only cycles, aggregate data and classify why `cross_venue_ev_available_count == 0`:

- non-exact equivalence;
- stale/future/missing quotes;
- Hyperliquid probability unavailable due to missing spot/vol/time;
- Polymarket book quality / one-sided books;
- true no-edge.

Deliverable: `docs/reports/YYYY-MM-DD-wide-observe-analysis.md` with blocker counts, data-quality bottlenecks, and next fixes. No profitability claims unless strict replay evidence supports them.

## Premortem

Frame: six months from now this plan failed.

Most likely failure: #23 was merged with stale PR body/plan text, and a future operator/agent treated outdated remaining-work or validation claims as current truth.

Most dangerous failure: missing economic inputs were closed in one path but still defaulted to zero/clean evidence in another path, letting EV/replay/scorecards overstate readiness.

Hidden assumption: closing structural fill stress reasons is equivalent to closing economic readiness across the whole evidence pipeline. It is not.

Plan revisions from premortem:

- make docs/evidence sync a PR #23 closeout blocker;
- keep injected-intent ledger pollution as a code blocker before merge;
- keep strict missing-economics behavior in this PR rather than deferring it;
- treat wide observe data as triage until strict replay/readiness gates prove otherwise.

## Immediate execution order

1. Slice A — completed in PR #23.
2. Slice B — completed in PR #23.
3. Targeted validation for A+B — completed.
4. Slice C — completed in PR #23.
5. Slice D — completed for the previous closeout batch.
6. Slice E — completed in PR #23.
7. Slice F — completed in PR #23.
8. Slice H — completed in PR #23: venue, client, and discovery numeric parser boundaries hardened.
9. Slice G — completed in PR #23: expected-value economics completeness now fails closed into Phase 3 governance/reviewer evidence.
10. Slice I — completed in PR #23: small observe-only sample analyzed in `docs/reports/2026-05-09-wide-observe-analysis.md`.
11. Slice J — completed in PR #23: residual replay/report economics paths now fail closed on missing explicit cost evidence.
12. Slice K — completed in PR #23: final review-point audit corrections for persisted replay missing-cost evidence and shadow-distribution EV economics completeness.
13. Final PR evidence sync: completed for the previous closeout batch.
14. Security/scalability review response — completed in PR #23: runtime-state separation, shared/exclusive ledger locks, cycle completion markers, and reproducible audit-gate scripts. Details: `docs/reports/2026-05-09-pr23-security-scalability-review-response.md`.
15. Final PR evidence sync: push docs/code, update PR body/comment, verify branch status/checks.

## Security/scalability review follow-up boundary

Artifact scale reduction remains intentionally deferred from PR #23 except for additive completion-marker metadata. Compression, payload splitting, or storage-format migration should be a separate PR because it changes reader/writer operational contracts and could obscure the safety review for runtime-state and ledger recovery.
