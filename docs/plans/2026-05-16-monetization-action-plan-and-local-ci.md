# Monetization Action Plan and Local CI Replacement

> **For Hermes:** This is the operating plan after PR #28 was merged. Keep the next monetization work evidence-first and advisory-only. GitHub-hosted Actions minutes are constrained, so prefer local/self-hosted validation evidence and avoid unnecessary hosted CI triggers until the budget resets.

**Date:** 2026-05-16

**Current baseline:** Latest reviewed money-readiness snapshot from `data/observe/artifacts`, cycle `1778906365`.

**GitHub Actions budget constraint:** GitHub usage alert shows `1,800 / 2,000` included minutes used (`90%`) with reset on `2026-06-01`. Treat hosted Actions minutes as scarce until reset.

---

## Executive status

The engineering proof-chain package is ready, but monetization is still blocked before the paper funnel.

- Code/PR infrastructure: high confidence after PR #28 merge.
- Paper monetization readiness: low; no paper-review shortlist candidate is currently ready.
- Tiny live canary readiness: blocked; prep artifacts exist, but `ready_for_live_submit=false` is correct.
- Capital/live readiness: blocked; no trusted positive after-cost candidate has passed the evidence chain.

Do **not** respond to this by relaxing gates. The next work is to make the upstream evidence chain nonzero and auditable.

---

## Current evidence snapshot

From cycle `1778906365`:

- `scanned_hypotheses`: `891`
- `proposed_candidates`: `891`
- `rejected_candidates`: `891`
- `promoted_candidates`: `0`
- `live_submit_attempts_in_cycle`: `0`
- `executions_submitted`: `0`
- `forecast_probability_available_count`: `0`
- `ev_available_rows`: `0`
- `positive_after_cost_rows`: `0`
- `execution_replay_total_count`: `0`
- `execution_replay_fill_qualified_count`: `0`
- `single_venue_candidate_rows`: `0`
- `paper_review_shortlist.candidate_count`: `0`

Single-venue discovery is the most promising near-term track:

- broad same-venue discovery `candidate_count`: `350`
- reprobe shortlist candidate count: `3`
- but fresh reprobe artifact currently has:
  - `candidate_count`: `0`
  - `fair_value_available_count`: `0`
  - `after_cost_edge_available_count`: `0`

Cross-venue locked arbitrage remains useful but should not monopolize the next slices:

- cross-venue candidate pairs: `2316`
- after prefilter: `16`
- exact pairs: `0`
- blockers include `missing_underlying`, `side_polarity_mismatch`, `missing_expiry`, `missing_settlement_source`, and `missing_target_price`.

---

## North-star proof chain

A candidate may move toward monetization only through this chain:

```text
candidate identity
  -> fresh executable quote/book
  -> trusted fair-value/probability provenance
  -> verified fee/spread/slippage/adverse-selection/capacity costs
  -> positive after-cost EV
  -> fill-qualified replay / paper fill realism
  -> OOS/window stability and regime checks
  -> paper-only shortlist
  -> separate explicitly approved tiny-canary package
```

Every missing link is a blocker, not a default value.

---

## Action plan

### Phase 0 — CI conservation and validation discipline

**Objective:** Stop burning GitHub-hosted minutes while keeping review quality high.

Immediate policy until the 2026-06-01 reset:

1. Use local validation as the default source of truth for development slices:
   - `./scripts/audit_gates.sh`
   - targeted `pytest` for changed modules
   - `scripts/analyze_money_readiness_snapshot.py --artifacts-dir data/observe/artifacts --pretty`
2. Do not rely on GitHub-hosted CI for every push.
3. Prefer PR body/checklist evidence containing local command, timestamp, branch, HEAD SHA, and result.
4. Trigger hosted Actions only for:
   - final pre-merge verification when needed;
   - workflow/CI changes themselves;
   - suspicious local-vs-remote portability risks.
5. For docs-only updates, avoid hosted CI entirely where possible.

**Deliverables:**

- Add a local validation manifest format, e.g. `docs/validation/YYYY-MM-DD-<sha>-local-gates.md`, recording:
  - branch + SHA;
  - Python version;
  - exact commands;
  - pass/fail output summary;
  - money-readiness snapshot file/cycle;
  - safety counters.
- Add a small helper script later if useful: `scripts/write_local_validation_manifest.py`.

**Acceptance:**

- Every PR update can be reviewed from local evidence without spending hosted minutes.
- Hosted CI usage drops to near-zero except final checks.

### Phase 1 — Local CI replacement, option A: server-local gate runner

**Objective:** Make local validation reproducible and auditable.

Implementation shape:

- Add `scripts/local_ci.sh` as the canonical local entry point:
  - prints repo, branch, SHA, Python version, timestamp;
  - runs `./scripts/audit_gates.sh`;
  - runs the money-readiness snapshot analyzer against `data/observe/artifacts` when artifacts exist;
  - writes a compact JSON/Markdown report under `artifacts/local-ci/` or `docs/validation/`.
- Keep it deterministic and shell-safe.
- Do not read secrets or live runtime env by default.

Pros:

- Zero GitHub-hosted minutes.
- Fastest to implement.
- Best for day-to-day agent development.

Cons:

- Does not prove Python 3.11/3.12/3.13/3.14 matrix portability unless we add local matrix containers or pyenv.
- Does not appear as a GitHub check unless manually reported in PR body/comment.

### Phase 2 — Local CI replacement, option B: self-hosted GitHub runner

**Objective:** Preserve GitHub check UX without consuming hosted minutes.

Implementation shape:

- Install a GitHub self-hosted runner on this server or a cheap isolated VM.
- Use a dedicated Unix user, e.g. `github-runner-ai-screener`.
- Configure runner labels: `self-hosted`, `linux`, `x64`, `ai-screener-ci`.
- Update `.github/workflows/ci.yml` to run on the self-hosted label for PRs.
- Keep runner isolated from `/etc/ai-screener/runner.env`, private keys, wallets, and live runtime state.
- Cache `.venv`/pip locally to reduce runtime.

Pros:

- GitHub PR still shows checks.
- Should not consume GitHub-hosted Actions minutes.
- Better reviewer ergonomics than manual PR comments.

Cons / safety concerns:

- Self-hosted runners execute code from PR branches; they must not have secrets or live trading credentials.
- Needs operational hardening and cleanup.
- If runner shares the production box, tests must not touch live services/state.

Recommended use:

- Best medium-term replacement.
- Do it after adding local gate reporting and after confirming runner isolation.

### Phase 3 — Workflow minute reduction

**Objective:** Make hosted Actions a scarce final-gate resource instead of default on every PR update.

Candidate workflow changes:

1. PR workflow becomes cheap by default:
   - one Python version only, probably `3.11` or the production runtime version;
   - optional full matrix only on `workflow_dispatch` or `push` to `main`.
2. Add path filters:
   - docs-only changes do not run hosted test matrix.
3. Add concurrency cancellation:
   - cancel superseded branch runs to avoid burning minutes on old commits.
4. Add explicit manual full-matrix workflow:
   - `workflow_dispatch` input `full_matrix=true`.
5. Optionally move full matrix to self-hosted runner once available.

Acceptance:

- A normal PR update should not launch four hosted Python jobs unless explicitly requested.
- Final pre-merge validation can still run full gates when it matters.

### Phase 4 — Fresh quote reprobe / fair-value / after-cost evidence

**Objective:** Make the broad same-venue discovery path produce nonzero, auditable fresh reprobe/FV/EV evidence.

Why this is next:

- Broad same-venue discovery already finds `350` advisory rows and a `3`-row reprobe shortlist.
- But the fresh reprobe artifact currently reports zero candidate rows and zero fair-value/after-cost availability.

Work packages:

1. Trace why broad same-venue reprobe artifact is stale/empty relative to current discovery rows.
2. Verify opt-in CLOB read-only `get_book` collector config survives `CycleRunnerConfig.apply_cli_overrides()`.
3. Make reprobe row dropout reasons visible:
   - no stable token/market identity;
   - book fetch error;
   - stale/future provider timestamp;
   - missing fair-value probability;
   - missing fee/cost/capacity;
   - paper funnel authorization missing.
4. Keep top-of-book capacity/spread separate from edge.
5. Require explicit `fair_value_probability` and finite fees/costs before EV fields become available.

Acceptance:

- `broad_same_venue_reprobe.artifact_present=true` on latest cycle.
- `candidate_count` is nonzero or every dropped candidate has a named reason.
- If candidates are still zero, the next blocker is specific and actionable.
- Paper/live authorization remains false.

### Phase 5 — Probability/FV availability repair

**Objective:** Move from `forecast_probability_available_count=0` to trusted, compare-only probability/FV rows for at least one narrow family.

Work packages:

1. Use forecast-scorecard repair output to choose the highest-confidence offline calibration target.
2. Make market-baseline vs model probability gaps auditable by segment.
3. Do not infer probability from confidence/score.
4. Keep shadow-calibrated candidates diagnostic until accepted by strict gates.

Acceptance:

- Nonzero accepted strict FV/probability rows on a fixture or bounded fresh smoke.
- `forecast_probability_available_count > 0` only when accepted evidence exists.
- No runtime policy consumes probability diagnostics.

### Phase 6 — Fee/cost/freshness/fill chain

**Objective:** Convert one narrow segment from “interesting” to “paper-evaluable”.

Work packages:

1. Fee provenance:
   - reject generic `fallback_fee` as evidence;
   - require fee source/artifact + verified timestamp.
2. Freshness:
   - split collector fetch time, provider book time, level/order time;
   - fail closed on future/stale provider timestamps.
3. Fill/replay:
   - create fill-qualified replay rows only after quote/FV/fee/capacity evidence exists.
4. EV:
   - compute positive-after-cost only after all costs are finite and nonnegative.

Acceptance:

- `ev_available_rows > 0` on a narrow segment.
- `positive_after_cost_rows > 0` only if evidence is complete.
- `execution_replay_fill_qualified_count > 0` before any paper shortlist.

### Phase 7 — Paper-only shortlist and later canary

**Objective:** Produce a bounded human-review candidate batch, still no live execution. In the current Paper PnL / LCB track this batch must carry up to five rows so it can satisfy the downstream sample floor.

Acceptance for paper-only shortlist:

- candidate has complete identity, FV/probability, fees/costs, freshness, fill/capacity, OOS stability;
- `paper_execution_authorized=false` remains false until separate approval;
- shortlist includes `why_not_live`.

Canary remains separate:

- new PR only after paper evidence exists;
- explicit user approval marker;
- tiny cap, stop conditions, divergence telemetry;
- kill switch defaults on.

---

## Premortem

**Frame:** Six months from now this plan failed.

**Most likely failure:** We spent the remaining GitHub Actions budget validating every small commit remotely, then stopped pushing meaningful slices because hosted CI was exhausted. Local validation was informal and not trusted, so development slowed down exactly when the monetization proof chain needed tight iteration.

**Most dangerous failure:** In an attempt to show progress, we changed workflow or gates so much that bad evidence slipped through: stale quotes, fallback fees, missing probability, or zero fill replay looked like positive EV. That would create false monetization confidence and could lead to unsafe live pressure later.

**Hidden assumption:** A local/self-hosted CI replacement can be trusted if it runs the same commands. That is only true if it is reproducible, isolated from live secrets/state, records branch/SHA/results, and periodically cross-checks against hosted CI.

**Plan changes from premortem:**

- Add local validation manifests before relying on local CI as a substitute.
- Treat self-hosted runner isolation as a safety task, not just DevOps convenience.
- Keep hosted full matrix as an explicit scarce final gate until self-hosted parity is proven.
- Prioritize upstream evidence repair over downstream dashboards.
- Require every “nonzero EV” improvement to name which proof-chain blocker moved and which authorization flags stayed false.

**Pre-execution checklist:**

- [ ] No live/signer/order-submit/runtime-policy path touched in proof-chain slices.
- [ ] Local gate report includes branch, SHA, Python version, commands, and safety counters.
- [ ] Hosted CI is not triggered unless the slice explicitly needs it.
- [ ] Any self-hosted runner has no access to production secrets or live trading env.
- [ ] Money-readiness snapshot shows blocker movement without paper/live authorization flips.

---

## Recommended immediate next slice

Implement **Phase 0 + Phase 1** first:

1. Add `scripts/local_ci.sh` or `scripts/write_local_validation_manifest.py`.
2. Add `docs/validation/` report format.
3. Run it once on current `main`.
4. Update PR/process docs to say: hosted CI is final/manual while budget is constrained.

Then implement **Phase 4** as the first monetization evidence slice: fresh quote reprobe / FV / after-cost evidence chain, advisory-only.

## Implementation status — 2026-05-16

Implemented in PR #31 / local ops:

- Self-hosted runner provisioned for `max-chad/ai-screener` with label `ai-screener-ci`.
- Default CI now targets `[self-hosted, Linux, X64, ai-screener-ci]` and runs `scripts/local_ci.sh`.
- `scripts/local_ci.sh` writes reproducible local validation manifests under `artifacts/local-ci/`.
- Hosted-style Python 3.11/3.12/3.13/3.14 matrix is manual-only via `workflow_dispatch full_matrix=true` and still targets the self-hosted runner.
- Read-only broad same-venue reprobe was enabled in the observe cron wrapper with limit `10`.
- Fresh observe cycle `1778911915` produced `broad-same-venue-reprobe-cycle-1778911915.json`:
  - `candidate_count=10`
  - `fresh_quote_candidate_count=10`
  - `fill_capacity_ready_count=10`
  - `fair_value_available_count=0`
  - `after_cost_edge_available_count=0`
  - `fair_value_unavailable_reason_counts={"no_accepted_forecast_scorecard_segments": 10}`
  - `fair_value_repair_label_counts={"run_market_baseline_calibration_shadow_experiment_offline": 10}`
  - `paper_execution_authorized=false`
  - `live_execution_authorized=false`
  - `live_submit_attempts_in_cycle=0`
  - `executions_submitted=0`

Interpretation: Phase 4 fresh quote reprobe is now nonzero and read-only; the next monetization blocker moved from “empty fresh reprobe” to strict FV/forecast scorecard acceptance plus requested-notional/fill-input completion. This is progress, not paper readiness.

Follow-up in this slice: forecast-scorecard repair artifacts and money-readiness snapshots now expose `repair_priority_rows` so the FV repair frontier is immediately actionable without reading every repair row. Latest observed priority is:

1. `orderbook_imbalance_reversion@2` — `shadow_gap_reduction_score=0.158984`, residual `0.005889`.
2. `orderbook_imbalance_reversion@3` — `shadow_gap_reduction_score=0.148103`, residual `0.006195`.
3. `orderbook_imbalance_reversion@1` — `shadow_gap_reduction_score=0.138638`, residual `0.000108`.

The latest money-readiness snapshot also exposes `single_venue_fv_repair_frontier`, matching current broad-reprobe candidate families to their own repair queue. Current reprobe candidates are all `spread_dislocation_mean_reversion`; the matched frontier is:

1. `spread_dislocation_mean_reversion@1` — `shadow_gap_reduction_score=0.079816`, residual `0.000814`.
2. `spread_dislocation_mean_reversion@2` — `shadow_gap_reduction_score=0.071278`, residual `0.004134`.
3. `spread_dislocation_mean_reversion@3` — `shadow_gap_reduction_score=0.067867`, residual `0.008437`.

All rows remain advisory-only with `paper_execution_authorized=false` and `live_execution_authorized=false`.

Additional summary-only diagnostic added: `cycle_summary.shadow_calibrated_forecast_probability` now exposes the calibration-shadow frontier without opening candidate rows. Latest snapshot:

- candidates: `880`
- shadow accepted: `0`
- source: `market_prior_only_bias=880`
- total gap reduction: `81.158521`
- top segment counts include `orderbook_imbalance_reversion@1=512`, `semantic_resolution_risk_monitor@2=210`, and `spread_dislocation_mean_reversion@1=59`
- `not_for_runtime_policy=true` is forced by the summarizer.

Latest larger slice adds a top-level `single_venue_strict_fv_promotion_gate` plus `plan_compliance`, so the snapshot now directly says whether the next strict-FV gate is open and what metric moves the plan. Current gate:

- ready: `false`
- candidates/fresh/fill-ready: `10/10/10`
- strict FV / after-cost available: `0/0`
- accepted strict scorecard segments: `0`
- shadow calibration candidates / shadow-acceptance frontier: `15/0`
- blocker counts: `no_accepted_forecast_scorecard_segments=10`, `strict_fv_ready_zero=1`, `strict_scorecard_accepted_segments_zero=1`
- next action: `repair_strict_forecast_scorecard_acceptance_offline`

New repair-artifact frontier added for future cycles: `strict_fv_calibration_review.shadow_acceptance_frontier_count` and `shadow_acceptance_frontier_segments` distinguish offline shadow candidates that pass the calibration/economics shadow from rows still blocked by metric/OOS deficits. This does not change `strict_fv_ready_count`, strict accepted scorecards, FV availability, or paper/live authorization.

Next strict-FV repair implementation added an extra bounded shadow candidate, `inverted_residual_weights_25pct`, to detect segments where current residual features are directionally harmful and an inverted low-amplitude residual clears offline calibration/economics. Regression locks it to advisory-only shadow output. A fresh observe run (`cycle 1778916672`) still shows `shadow_acceptance_frontier_count=0` and all 15 live repair rows selecting `market_prior_only_bias`, so this candidate improved offline coverage but did not move current live artifacts over the frontier.

Latest threshold-frontier diagnostics now record remaining shadow gaps after the selected calibration candidate. Fresh observe `cycle 1778917583` shows the actual post-shadow blockers are still probability/economics, not CLOB capacity:

- `shadow_calibration_remaining_gap_totals`: `brier=0.003506`, `log_loss=0.08936`, `net_pnl_delta_bps=86.812888`
- `shadow_calibration_primary_remaining_gap_counts`: `log_loss_improvement_gap=11`, `net_pnl_delta_gap_bps=2`
- `strict_fv_calibration_review.shadow_acceptance_frontier_count=0`

This keeps the next repair evidence-first: target log-loss calibration for the 11 dominant remaining-gap rows, while separately auditing the 2 net-PnL rows. No FV/provenance/paper/live flags change.

Latest log-loss repair slice added `market_prior_bias_caps_10pct`, a conservative prior-anchored shadow candidate with residual features disabled and global/family/total bias caps reduced to 10%. Fresh observe `cycle 1778918370` selected it on 5 of 15 rows and materially shrank the remaining frontier:

- label counts: `market_prior_bias_caps_10pct=5`, `market_prior_only_bias=10`
- `shadow_calibration_remaining_gap_totals`: `brier=0.000625`, `log_loss=0.01301`, `net_pnl_delta_bps=38.440021`
- `shadow_calibration_primary_remaining_gap_counts`: `log_loss_improvement_gap=9`, `net_pnl_delta_gap_bps=4`
- `strict_fv_calibration_review.shadow_acceptance_frontier_count=0`

This is still advisory-only and not accepted FV evidence. It cuts the largest previous residual gaps but leaves the gate closed until a strict scorecard segment is accepted and provenance is minted.

Latest after-cost repair slice added an isolated `market_prior_no_bias_no_trade` diagnostic lane inside the shadow experiment. It is not allowed to replace the selected calibration candidate; it only answers whether the remaining net-PnL gap is caused by taking any edge at all versus probability calibration. Fresh observe `cycle 1778919099` shows:

- main shadow labels: `market_prior_bias_caps_10pct=6`, `market_prior_only_bias=9`
- after-cost shadow candidates: `market_prior_no_bias_no_trade=3`
- after-cost net-gap reduction total: `29.686987 bps`
- after-cost shadow remaining net gap: `0.0 bps`
- post-shadow remaining primary gaps: `log_loss_improvement_gap=8`, `net_pnl_delta_gap_bps=4`, `brier_improvement_gap=1`
- `strict_fv_calibration_review.shadow_acceptance_frontier_count=0`

Interpretation: for 3 rows, the after-cost problem is explained by edge-taking/trade selection and can be neutralized by a no-trade prior lock; this remains diagnostics only. The strict gate stays closed because probability improvements/accepted-scorecard provenance are still absent.

Latest frontier-packaging slice added compact rows for `shadow_acceptance_frontier` and `shadow_near_acceptance_frontier` into the repair artifact, money-readiness snapshot, and family-level FV repair frontier. Fresh observe `cycle 1778920517` shows:

- `shadow_acceptance_frontier_count=1`: `semantic_resolution_risk_monitor@3`
- `shadow_near_acceptance_frontier_count=3`: `semantic_title_rules_divergence_monitor@2`, `semantic_resolution_risk_monitor@2`, `semantic_title_rules_divergence_monitor@1`
- `next_shadow_frontier_action=formalize_shadow_frontier_scorecard_provenance_offline`
- post-shadow remaining primary gaps: `log_loss_improvement_gap=10`, `net_pnl_delta_gap_bps=2`
- after-cost shadow candidates: `5`, net-gap reduction total `15.966132 bps`

This moves the evidence chain from generic calibration repair to a concrete provenance formalization queue while preserving fail-closed runtime/paper semantics.

Latest formalization-packaging slice adds `shadow_frontier_formalization_package` on top of the frontier rows. It is explicitly advisory/fail-closed: it can identify rows that are ready for offline scorecard/provenance materialization, but it keeps `fair_value_available_count=0`, `strict_fv_ready_count=0`, `paper_execution_authorized=false`, and `live_execution_authorized=false` until a separate provenance materialization step exists.

Fresh observe `cycle 1778921231` shows the current live sample has no fully shadow-accepted frontier rows, but seven near-frontier rows remain queued for offline threshold/probability repair:

- `shadow_acceptance_frontier_count=0`
- `shadow_near_acceptance_frontier_count=7`
- top near-frontier row: `semantic_title_rules_divergence_monitor@2`, `log_loss_improvement_gap=0.000001`
- `next_shadow_frontier_action=repair_shadow_calibration_thresholds_offline`

## Progress accounting

- Current plan compliance: `100%` for this new post-PR28 action plan on the latest fresh observe cycle.
- CI/local validation substrate: `80%` — self-hosted default runner and local manifest are live; remaining hardening is runner isolation review and optional full-matrix self-hosted proof.
- Monetization evidence chain: `85%` — fresh reprobe is nonzero, shadow frontier is accepted, offline FV provenance is materialized, strict-FV verification exists, strict scorecard repair/materialization audit rows are queued, fail-closed offline scorecard artifact records are represented, after-cost EV revalidation is represented, positive after-cost edge verification is represented, paper-only shortlist review is queued, and the explicit manual paper-review authorization boundary is now surfaced fail-closed; runtime/live/paper authorization remain blocked.
- Overall monetization readiness remains blocked-before-paper-funnel.
- Latest slice adds `single_venue_manual_paper_review_authorization_boundary`: a fail-closed manual-decision boundary derived only from paper-only shortlist review rows. It marks the review boundary ready while forcing `runtime_policy_eligible=false`, `strict_fv_ready=false`, `paper_execution_authorized=false`, and `live_execution_authorized=false` until a separate explicit authorization command/runbook exists.
- Success for the next slice is strict scorecard/FV gate repair or a separately approved paper-only canary package; runtime/live authorization is still out of scope.

## Implementation status — 2026-05-17 paper PnL / LCB hardening

Follow-up slice after PR #31 adds the first paper-PnL proof hardening without changing live/funding authorization:

- `scripts/run_paper_only_canary.py` now carries richer paper-fill evidence from observe artifacts into the bounded paper-only artifact:
  - executable order-book snapshot id;
  - book timestamp;
  - quote age;
  - capacity p10 / max safe order size;
  - markout price/window;
  - adverse-selection reserve;
  - book-walk simulated fill metadata and fill-quality label.
- `scripts/analyze_money_readiness_snapshot.py` now treats `capacity_divergence_bps` as necessary but not sufficient: capacity p10 / max safe size must support intended paper notional.
- Paper PnL / LCB review now surfaces unique candidate/market counts and per-segment review rows, blocks aggregate positive LCB if one candidate or one market dominates the sample, and now also blocks high sample concentration before tiny-live prep (`top_candidate_sample_share` / `top_market_sample_share` > 60%). The exact 60% boundary is regression-tested as allowed so the threshold stays explicit.
- Paper-only shortlist/review now carries up to five rows through shortlist -> manual boundary -> canary authorization, and canary authorization requires at least five offline-positive candidates, matching the downstream Paper PnL / LCB minimum-row gate so a too-small paper batch does not masquerade as trading-readiness evidence.
- Tiny-live prep now requires a full paper-mode live-vs-shadow divergence telemetry schema instead of treating `capacity_divergence_bps` alone as enough:
  - expected limit/fill;
  - paper simulated fill;
  - explicit placeholder for future live observed fill;
  - spread at decision/submit;
  - quote age;
  - slippage/adverse-selection deltas;
  - cancel/replace/rejection fields;
  - post-trade markout and mode;
  - quote/book freshness cap (`quote_age_seconds <= 300s`), so stale but otherwise complete telemetry still blocks operator readiness.

Safety contract preserved:

- no live submit/cancel/replace/signer/runtime-policy paths touched;
- paper/live execution authorization remains fail-closed in summary packages;
- `ready_for_live_submit` and `ready_to_load_funds` remain outside this slice.
