# Money Extraction Blocker Action Plan

> **Closeout supersession — 2026-05-19:** This file is historical evidence, not an active continuation plan. The current alpha hypothesis is closed and the repository is preserved as a research base. See `../reports/2026-05-19-ai-screener-closeout.md` and `../../README.md` before using any older roadmap text.

> **For Hermes:** Do not continue this monetization work package as the current alpha. Use this file only as the audit trail for why the closeout decision was made, unless the user explicitly asks for historical reconstruction.

**Goal:** Convert the current “paper canary evidence exists, but money extraction is blocked” state into an explicit, machine-readable blocker/action plan and then burn down blockers in order.

**Architecture:** Keep live/funding/runtime policy closed. First make the current blockers visible in the snapshot as an ordered development queue, then add evidence slices that increase fresh paper sample quality, paper PnL LCB confidence, live-vs-shadow telemetry completeness, and only later tiny-live/funding approval packages.

**Tech Stack:** Python snapshot analyzer (`scripts/analyze_money_readiness_snapshot.py`), paper canary runner (`scripts/run_paper_only_canary.py`), observe artifacts under `data/observe/artifacts`, pytest, local/self-hosted CI.

---

## Current evidence baseline

Latest audited state from `data/observe/artifacts` / cycle `1779038787` plus targeted paper markout reprobe `paper-markout-reprobe-1779039709.json`:

- Observe/runtime remains closed for live activity: `live_submit_attempts_in_cycle=0`, `executions_submitted=0`.
- Strict single-venue FV gate remains the upstream paper-review basis:
  - `accepted_segment_count=5`
  - `strict_fv_ready_count=5`
  - `fair_value_available_count=5`
  - `after_cost_edge_available_count=5`
  - `positive_after_cost_edge_count=5`
- Latest bounded paper canary evidence exists:
  - `row_count=5`
  - `submitted_order_count=5`
  - `latest_batch_fresh_identity_count=5`
  - `latest_batch_reused_identity_count=0`
  - `live_submit_attempts=0`
  - `executions_submitted=0`
- Targeted public-CLOB markout/capacity reprobe made the batch review-ready:
  - `paper_pnl_sample_count=5`
  - `markout_ready_count=5`
  - `capacity_ready_count=5`
- Current blocker is now persistent negative Paper PnL/LCB across fresh samples, not missing markout/capacity evidence:
  - latest batch: `mean_paper_pnl=-0.05179291`, `median_paper_pnl=-0.02666667`, `lower_confidence_bound=-0.09891846`
  - cumulative matched paper history: `paper_pnl_sample_count=10`, `eligible_paper_artifact_count=2`
  - cumulative mean/median/LCB: `mean_paper_pnl=-0.03977888`, `median_paper_pnl=-0.02313725`, `lower_confidence_bound=-0.06584117`
  - cumulative blockers: `paper_pnl_mean_nonpositive`, `paper_pnl_median_negative`, `paper_pnl_lcb_negative`, `paper_drawdown_proxy_exceeds_cap`, `paper_pnl_lcb_persistent_negative_across_fresh_samples`
  - primary blocker: `paper_pnl_lcb_persistent_negative_across_fresh_samples`
  - required next action: `repair_candidate_quality_before_more_paper_sampling`
- Tiny live and funding remain correctly closed:
  - `ready_for_live_submit=false`
  - `ready_to_load_funds=false`
  - `runtime_policy_eligible=false`
  - `paper_execution_authorized=false`
  - `live_execution_authorized=false`

## Existential monetization status — 2026-05-18

**Verdict:** `PAUSE_AND_PROVE`, not live/paper authorization.

**Blunt status:** the engineering evidence chain is now strong enough to reject weak hypotheses, but monetizable alpha remains unproven. Current paper evidence is negative; continuing the same candidate direction without a new proof/disproof artifact would be self-deception.

**Current direction decision:** quarantine the losing paper-PnL direction and continue only bounded alternate-family proof. The next useful work is not more paper sampling of the same direction; it is proving or falsifying the prediction-market constraint-graph / alternate-family frontier.

**Current proof frontier:**

- Paper LCB remains negative across cumulative fresh samples: `mean=-0.03977888`, `median=-0.02313725`, `LCB=-0.06584117`.
- `prediction_market_alpha_map` has no materialized positive/paper-review candidates in the latest snapshot.
- Constraint graph has blocked rows that may hide edge, but they are not admissible yet because proof terms are missing:
  - primary blocker: `missing_rules_provenance` / missing named resolution source;
  - secondary blocker: `constraint_not_exact`;
  - rules prose remains diagnostic only and must not clear provenance.
- Same-venue reprobe has fresh candidates but still lacks strict FV / requested-notional / positive after-cost evidence.

**Next implementation lane:** add a top-level `existential_monetization_status` summary to the money-readiness snapshot. It must encode the operator answer directly:

- `verdict`: `PAUSE_AND_PROVE` / `CONTINUE_BOUNDED` / `READY_FOR_PAPER_REVIEW` / `READY_FOR_LIVE_REVIEW` / `KILL`;
- current direction decision: quarantine losing direction vs continue bounded proof;
- required proof/disproof artifact: first `constraint_graph_resolution_source_provenance_repair_package` when `missing_rules_provenance` dominates;
- proof frontier counts and sanitized rows;
- all paper/live/funding/runtime flags forced false.

### Premortem

**Frame:** 6 months from now this plan failed.

**Most likely failure:** we kept adding diagnostics and repair queues, but never exposed a single top-level existential verdict, so future sessions continued polishing losing families instead of proving/falsifying the current frontier.

**Most dangerous failure:** a positive-looking constraint or alpha-map row accidentally became interpreted as permission to paper/live trade because engineering health, candidate counts, or source presence got confused with edge evidence.

**Hidden assumption:** blocked constraint-graph rows contain recoverable edge. The plan must allow the opposite outcome: after named-source/exactness/freshness/fill repair, the lane may still be `KILL` / no edge.

**Plan changes from premortem:**

- Add a machine-readable existential status block separate from `money_extraction_blocker_plan`.
- Treat constraint-graph repair as a proof/disproof artifact, not as paper readiness.
- Force authorization flags false even under hostile source payloads.
- Preserve `KILL` / falsification as a valid successful outcome.

**Pre-execution checklist:**

- [x] RED test: negative Paper PnL + killed current direction + blocked constraint graph yields `PAUSE_AND_PROVE`.
- [x] RED test includes hostile true authorization fields and expects forced false output.
- [x] GREEN: build `existential_monetization_status` from existing snapshot packages.
- [x] Targeted tests and full gates pass.
- [x] Bounded diff-only review checks no readiness/authorization overclaim.

### Broad follow-up slice — resolution-source proof/disproof package

**Status:** implemented in the current PR as top-level `constraint_graph_resolution_source_provenance_repair_package`.

**Objective:** Turn the existential `PAUSE_AND_PROVE` verdict into a concrete proof/disproof artifact for the dominant constraint-graph blocker, without letting rules prose or hostile source flags become authorization.

**Implemented evidence:**

- Reads the latest `polymarket-constraint-graph-source-rows-cycle-*.json` alongside the graph artifact.
- Groups blocked resolution-source provenance graph rows (`missing_rules_provenance` and `generic_rules_provenance`) by `event_id + relation_group`.
- Emits a bounded repair package with:
  - `missing_rules_provenance_blocked_count`, `generic_rules_provenance_blocked_count`, and `resolution_source_provenance_blocked_count`;
  - full source-row `rules_source_status_counts`;
  - per-frontier `source_row_status_counts`;
  - `rules_text_available_count` and `rules_text_is_admissible_proof=false`;
  - accepted source fields: `resolution_source`, `resolutionSource`, `rules_source`;
  - rejected fields: `rules_text`, `rules`, `question`, `title`, `public_source_provenance`;
  - sanitized source-row samples with paper/live/runtime flags forced false.
- Current snapshot route now points directly to:
  - `required_next_action=materialize_named_resolution_source_for_constraint_graph_or_falsify_rows`;
  - `required_proof_disproof_artifact=constraint_graph_resolution_source_provenance_repair_package`.

**Current observed result:**

- `schema_version=constraint_graph_resolution_source_provenance_repair_package_v2`
- `status=blocked_v2_resolution_source_provenance_exhausted_requires_falsification`
- `required_next_action=falsify_or_drop_unrepairable_constraint_graph_rows_without_named_resolution_source`
- `source_schema=polymarket_constraint_graph_source_rows_v2`; artifact-level materialization counts are `{"explicit_market_named_resolution_source": 44, "missing_explicit_resolution_source": 30}`.
- For the currently blocked provenance groups: `materialized_named_source_group_count=0`, `falsification_required_group_count=11`.
- `repair_status_counts={"falsify_or_drop_missing_named_resolution_source_rows": 30}`
- paper/live/funding/runtime remain false.

**Follow-up implemented:** The package now recomputes source materialization from accepted fields (`resolution_source`, `resolutionSource`, `rules_source`) instead of trusting advisory `rules_source_status`. It classifies each blocked group as either ready for graph rebuild after named source materialization or needing falsification/drop because the source is missing/generic. `rules_text`, question/title text, and `public_source_provenance` remain explicitly non-admissible.

**Producer/graph repair implemented:** `polymarket_constraint_graph_source_rows` is now schema v2 for fresh cycles. It preserves explicit upstream named sources from market/event fields (`resolution_source`, `resolutionSource`, `rules_source`, and nested `event`/`events[]` variants) with `accepted_source_field` and `rules_source_materialization`, while still refusing to mint a source from rules prose. Snapshot packages also surface `source_artifact_materialization_counts` when present. Constraint-graph generation now blocks generic explicit resolution sources as `generic_rules_provenance` before emitting candidate rows; a generic source can enter the repair/falsification queue, but cannot become a candidate with only an internal `resolution_risk_status=blocked` label.

**V2 exhaustion implemented:** Once a fresh v2 source-row artifact has been used and every currently blocked provenance group still has only missing/generic accepted sources, the existential required action moves from another materialization loop to `falsify_or_drop_unrepairable_constraint_graph_rows_without_named_resolution_source`. This does not kill the whole project; it kills/drops the exhausted constraint-graph rows unless a separate external-source lane supplies admissible named evidence.

**Falsify/drop routing implemented:** After the v2 exhaustion package has classified the current provenance rows as unrepairable, the alpha-map generation package treats that constraint-graph lane as falsified instead of reopening `constraint_graph_blocked_candidates`. The money plan and existential status both preserve the exhausted repair status for audit, but they no longer point the next agent back into the dead source-materialization loop.

**Next-family lane routing implemented:** To reduce future iterations, the bounded alpha-map generation package now emits ordered `next_candidate_family_lanes`. When the graph provenance lane is exhausted and broad same-venue reprobe candidates exist, the top lane is `same_venue_reprobe_strict_fv_repair`; the analyzer then materializes `same_venue_reprobe_strict_fv_notional_spread_repair_package` and `same_venue_after_repair_revalidation_package`. If any same-venue rows survive the spread filter, the top-level route is `materialize_requested_notional_and_strict_fv_links_for_spread_filtered_same_venue_reprobe`; if no rows survive spread, the route is `rerun_same_venue_fresh_quote_reprobe_or_kill_family_before_notional_fv_repair` and notional/FV repair is explicitly deferred. The packages surface candidate counts, fresh-quote counts, strict-FV/notional/spread repair buckets, deferred repair counts, sanitized sample rows, spread-filter/revalidation survivorship, and keep every paper/live/funding/runtime flag false.

**Money-printing readiness implemented:** The snapshot now emits `money_printing_readiness_report` as the blunt operator-facing answer. Current verdict is `NOT_READY_PAUSE_AND_PROVE`, `readiness_percent=0`, and `money_printing_ready=false` until monetizable alpha, same-venue after-cost revalidation, paper PnL LCB, funding, and live-submit boundaries all pass separately. This report deliberately ignores hostile source authorization flags and forces paper/live/funding/runtime false.

**Spread-survivor strict-repair scoping implemented:** Same-venue strict-FV/notional repair now separates full-artifact spread survivors from spread-failed deferred rows before emitting repair-track counts. Requested-notional and strict-FV materialization counts are scoped to candidates that survive the spread filter, while wide-spread rows remain in `spread_filter_or_fresh_reprobe` / `deferred_repair_track_counts`; this avoids sample-limited or spread-failed rows inflating the actionable notional/FV repair frontier.

**Fresh zero-spread-survivor kill routing implemented:** When the same-venue reprobe artifact is present, all candidates are fresh, and the spread filter still leaves zero survivors, the strict-repair package now emits `status=failed_fresh_same_venue_reprobe_zero_spread_survivors`, `spread_viability_decision=kill_same_venue_family_or_expand_next_alpha_family`, and routes to `kill_same_venue_spread_dislocation_family_or_expand_next_alpha_family_offline`. This prevents looping back into notional/FV materialization or another routine fresh-spread reprobe after fresh evidence already proved the family has no viable spread survivors.

**Advisory requested-notional materialization implemented:** Same-venue reprobe repair now derives a bounded advisory `requested_notional=1.0` from positive `top_of_book_capacity_notional` when the source row lacks an explicit requested notional. This only clears the requested-notional repair bucket; it keeps paper/live/runtime/funding flags false and leaves strict-FV linkage as the current blocker for spread-filter survivors. Zero/non-positive top-of-book capacity remains blocked as `missing_requested_notional`.

**Current-lane falsification routing implemented:** Once both the constraint-graph provenance lane and the fresh same-venue spread-dislocation lane are exhausted/falsified, the bounded alpha-map generation package now marks `status=blocked_current_candidate_lanes_falsified`, moves `next_candidate_family_lane` to `prediction_market_alpha_family_expansion`, and routes the top-level plan/existential/money-printing next action to `expand_or_falsify_next_prediction_market_alpha_family_offline`. The exhausted same-venue lane remains visible as `falsified_or_exhausted` and must not be reopened without new fresh spread-survivor evidence; all authorization/runtime flags remain false.

**Strict-FV linkage falsification implemented:** When same-venue rows survive the spread filter but their families still have no accepted/shadow-accepted strict-FV scorecard linkage, the strict repair package now emits `status=failed_no_accepted_strict_fv_linkage_for_spread_survivor_families`, records the missing family list, and routes to `kill_same_venue_strict_fv_unlinked_family_or_expand_next_alpha_family_offline`. This prevents repeatedly asking future runs to “link accepted strict FV” for a family that has no accepted strict-FV evidence in the current forecast scorecard frontier. When survivor families are mixed, the package now emits `status=blocked_mixed_strict_fv_linkable_and_unlinked_survivor_families`, separates `strict_fv_linkage_linkable_*` from unlinked rows, annotates row-level linkage status, and routes to `materialize_available_strict_fv_links_and_kill_unlinked_same_venue_families_offline` instead of treating every survivor as equally repairable. The strict package now also emits bounded `strict_fv_link_materialization_rows` and `strict_fv_unlinked_candidate_kill_rows` so the next step can materialize only available offline scorecard links while killing/unselecting families with no accepted strict-FV linkage; every emitted row remains advisory-only with paper/live/runtime false. The bounded alpha-map generation package treats fully falsified/exhausted same-venue lanes as a reason to move the next lane to `prediction_market_alpha_family_expansion`; all paper/live/funding/runtime flags remain false.

**Alpha-family expansion frontier implemented:** Once current constraint-graph and same-venue lanes are falsified/exhausted, the snapshot now emits `prediction_market_alpha_family_expansion_package`. It makes the next offline proof/disproof lane concrete instead of leaving a generic expansion instruction: current primary lane is `cross_venue_locked_arbitrage_identity_repair`, blocked by zero exact pairs, no EV/positive-after-cost rows, fallback-fee provenance, and missing Hyperliquid probability provenance. The companion `hyperliquid_probability_provenance_repair` lane is surfaced as compare-only input repair. The package is advisory-only and forces paper/live/funding/runtime/trading flags false even if source packages contain hostile true authorization flags.

**Cross-venue alpha repair frontier implemented:** The snapshot now emits `cross_venue_alpha_family_repair_package` when the alpha-family expansion route selects cross-venue locked arbitrage repair. It classifies full-artifact counts (not bounded samples) across contract identity terms, side polarity, fee provenance, EV/positive-after-cost availability, and Hyperliquid probability provenance, while emitting only sanitized bounded frontier rows. Current observed route is `primary_blocker=missing_contract_identity_terms`, `status=blocked_contract_identity_repair_before_fee_ev_revalidation`, and `required_next_action=repair_or_falsify_polymarket_contract_identity_terms_before_cross_venue_fee_ev_revalidation`; paper/live/funding/runtime/trading remain false.

**Cross-venue identity-triage context hardening implemented:** The cross-venue repair package now distinguishes true Polymarket contract-identity repair from a missing-source-context triage blocker. If every current identity-blocked PM↔HL pair lacks Polymarket `question`/`title`/`slug`/`rules_text` context in the arbitrage artifact, it emits `status=blocked_cross_venue_identity_triage_context_missing`, `primary_blocker=polymarket_source_context_missing_for_identity_triage`, and routes to `materialize_polymarket_question_title_slug_context_for_cross_venue_identity_triage` before attempting identity repair. If context proves the PM row is explicitly non-crypto while paired against a crypto HL binary, it routes to discovery narrowing/drop instead of minting contract terms. Current observed result: all 40 identity-blocked pairs are `source_context_missing`, so the next safe slice is source-context materialization/propagation for cross-venue identity triage, not live/paper authorization.

**Cross-venue source-context propagation implemented:** Polymarket normalized outcome rows now preserve source context (`question`, `title`, `event_title`, `slug`, `event_slug`) and cross-venue non-exact/advisory rows propagate those fields into sanitized left/right identities. This converts the previous `source_context_missing` triage loop into a real next-cycle proof/disproof step: crypto-like context can proceed to strict contract-term repair, while non-crypto PM rows paired against Hyperliquid crypto binaries can be dropped/narrowed. The propagated context is reporting-only; it does not add runtime signals, paper authorization, live authorization, or exactness by itself.

**Mixed cross-venue triage routing implemented:** Cross-venue repair evidence can be mixed (`non_crypto_polymarket_context` plus unresolved/unknown context), so the repair package and money blocker plan route to `drop_non_crypto_pairs_and_materialize_missing_context_before_cross_venue_identity_repair` instead of pretending all rows are ready for contract-term repair. The package exposes `identity_triage_repair_actions` for dropping/narrowing non-crypto Polymarket pairs and classifying unknown context before any fee/EV revalidation. All authorization/runtime flags remain forced false, including hostile source flags.

**Unknown-only cross-venue triage routing implemented:** When every current identity-blocked PM↔HL pair has source context but the context is neither crypto-price-like nor known non-crypto, the repair package now emits `status=blocked_cross_venue_unknown_identity_triage_before_identity_repair`, `primary_blocker=unknown_polymarket_context_before_contract_identity_repair`, and routes to `classify_unknown_polymarket_context_or_expand_next_alpha_family_offline`. This prevents an all-unknown triage set from falling through to generic contract identity repair before the Polymarket context has been classified/falsified. Current observed result after this slice: `contract_identity_triage_counts={"unknown_context": 40}` and `identity_triage_repair_actions=["classify_unknown_polymarket_context_before_identity_repair"]`; paper/live/funding/runtime remain false.

**Acceptance:** These packages are still not edge evidence. They are repair/falsification queues. Passing requires named non-generic resolution-source evidence or repaired exact cross-venue identity/probability/fee/freshness/fill proof plus after-cost revalidation. Failure to materialize named source evidence, fresh spread survivors, exact pairs, source context, context classification, or valid probability provenance is a valid kill/falsification outcome for those rows/families.

---

## Ordered blocker burndown

### 1. Primary blocker: paper PnL / LCB quality

**Objective:** Move from “one lucky paper sample” to a conservative paper-PnL package that passes without outlier dependence.

**Current failure:** LCB is negative and aggregate mean depends on one positive outlier.

**Required evidence:**

- minimum sample count remains explicit and met;
- fresh candidate identities, not reused stale payloads;
- mean PnL > 0;
- median PnL >= 0;
- lower confidence bound >= 0;
- drawdown proxy within cap;
- capacity p10 supports intended size;
- no candidate/market concentration;
- no outlier dependence.

**First implementation task:** Add a top-level `money_extraction_blocker_plan` summary to the money-readiness snapshot that names this blocker as primary, includes the exact failed gates, and tells operators/dev agents to collect fresh paper samples rather than touch live/funding.

### 2. Same-venue reprobe follow-up: turn fresh quote candidates into usable EV rows

**Objective:** Make broad same-venue reprobe diagnostics actionable without confusing them with paper readiness.

**Current state:** `candidate_count=10`, `fresh_quote_candidate_count=10`, `fill_capacity_ready_count=10`, but `fair_value_available_count=0` and `positive_after_cost_edge_count=0` for reprobe rows.

**Current blockers:** `no_accepted_forecast_scorecard_segments`, `missing_requested_notional`, `wide_spread`.

**Next implementation after primary plan summary:** Surface same-venue reprobe as a secondary blocker/action track with named next repairs: requested-notional propagation, strict FV linkage, and spread/liquidity filtering.

### 3. Cross-venue locked arbitrage remains blocked

**Objective:** Keep cross-venue as a separate repair track without letting it monopolize monetization work.

**Current state:** `candidate_pair_count=3388`, `exact_pair_count=0`, `ev_available_count=0`, `positive_after_cost_count=0`, fee state `fallback_fee`.

**Current blockers:** `missing_expiry`, `missing_settlement_source`, `missing_target_price`, `missing_underlying`, `side_polarity_mismatch`, missing fee provenance.

**Next repair:** Contract identity/exactness + side polarity + fee provenance before any EV claim. Do not route this into paper/live authorization.

### 4. Tiny-live prep only after paper PnL clears

**Objective:** Prepare operator-review-only tiny-live manifest only after paper PnL/LCB passes.

**Current blockers:** paper PnL review missing, explicit operator marker missing, live-vs-shadow telemetry missing.

**Required telemetry:** expected limit/fill, paper simulated fill, live observed placeholder, spread fields, quote age, slippage/adverse-selection deltas, rejection/cancel fields, post-trade markout, and capacity divergence.

### 5. Funding/live submit are last, explicit approvals

**Objective:** Keep capital and submit blocked until paper PnL, tiny-live prep, funding boundary, and live-submit approval all pass in separate reviewed packages.

**Non-goals:** No funding, no live submit, no signer/private-key changes, no runtime policy flips, no threshold relaxation.

---

## Implementation tasks

### Task 1: Add machine-readable `money_extraction_blocker_plan`

**Files:**

- Modify: `scripts/analyze_money_readiness_snapshot.py`
- Modify: `tests/scripts/test_analyze_money_readiness_snapshot.py`

**TDD steps:**

1. RED: add a test that creates a failing paper PnL package plus same-venue/cross-venue blockers and expects `money_extraction_blocker_plan.primary_blocker_id == "paper_pnl_lcb_review_missing"`.
2. GREEN: add a pure builder that summarizes primary/secondary blockers and forced-false authorization flags.
3. Integrate it into `build_summary`.
4. Verify targeted tests and latest real snapshot.

**Acceptance:**

- Top-level summary exists.
- It names paper PnL/LCB as primary when LCB is blocked.
- It includes secondary same-venue and cross-venue repair tracks.
- It forces `paper_execution_authorized=false`, `live_execution_authorized=false`, `ready_to_load_funds=false`, `ready_for_live_submit=false`, `runtime_policy_eligible=false`.
- It never changes runtime behavior.

### Task 2: Fresh paper-sample expansion diagnostics

**Status:** implemented in the follow-up PR #33 slice as `fresh_paper_sample_expansion_diagnostics` in the money-readiness snapshot.

**Files:**

- Modify: `scripts/run_paper_only_canary.py`
- Modify: `scripts/analyze_money_readiness_snapshot.py`
- Modify tests under `tests/scripts/`

**Objective:** Make it obvious whether the next paper batch is blocked by reused payload identities, expired authorization, missing current canary package, or insufficient fresh same-family candidates.

**Implemented evidence:**

- The snapshot now reports fresh-sample expansion status separately from paper PnL/LCB status.
- It preserves reuse-guard and batch materialization telemetry when present:
  - `fresh_payload_candidate_reuse_guard_enabled`
  - `excluded_reused_candidate_count`
  - `selected_candidate_count`
  - `skipped_candidate_count`
  - `omitted_missing_payload_authorization_count`
  - `skipped_missing_payload_fields`
  - `authorized_plan_ready_count`
  - `submitted_order_count`
- It maps blockers to exact next actions:
  - stale/missing paper authorization → refresh authorization package;
  - missing explicit paper authorization → record explicit authorization;
  - payload gaps → materialize executable payloads;
  - reused/exhausted payloads → expand fresh payload candidate pool;
  - incomplete authorized batch → rerun full authorized batch;
  - clean paper batch → review paper PnL/LCB/drawdown/capacity/divergence.

**Acceptance:** Fresh-sample blockers are named and no live/funding flags change.

### Task 3: Same-venue reprobe EV repair queue

**Status:** implemented in PR #32 as `same_venue_reprobe_repair_queue` in the money-readiness snapshot.

**Objective:** Convert reprobe blockers into row-level repair buckets: missing requested notional, missing strict FV linkage, missing/sloppy cost inputs, wide spread, low capacity.

**Implemented evidence:**

- Adds a top-level advisory/fail-closed repair queue from the bounded `broad_same_venue_reprobe` sample rows.
- Preserves aggregate reprobe counts while surfacing row-level repair buckets:
  - `missing_requested_notional`
  - `missing_strict_fv_linkage`
  - `missing_or_sloppy_cost_inputs`
  - `wide_spread`
  - `low_capacity`
  - `non_positive_after_cost_edge`
- Current audited artifact state: `candidate_count=10`, `fresh_quote_candidate_count=10`, `fair_value_available_count=0`, `positive_after_cost_edge_count=0`, sampled repair buckets `missing_requested_notional=3`, `missing_strict_fv_linkage=3`, `wide_spread=2`.
- Current same-venue next action: `repair_reprobe_requested_notional_before_ev_review`.
- All paper/live/funding/runtime flags stay false.

**Acceptance:** Snapshot can answer “why did this fresh quote candidate not become EV-positive?” without reading raw rows.

### Task 4: Live-vs-shadow telemetry completeness package

**Status:** implemented in PR #32 as fail-closed telemetry completeness hardening for `tiny_live_prep_manifest_package`.

**Objective:** Once paper PnL passes, make tiny-live prep fail only on concrete missing telemetry fields, not generic readiness.

**Implemented evidence:**

- Requires the full paper-mode live-vs-shadow schema before `operator_review_manifest_ready=true`:
  - expected/shadow/paper fill prices;
  - explicit pre-live `live_observed_fill_price` key (`null` allowed);
  - spread at decision/submit;
  - quote age with `max_quote_age_seconds=300`;
  - slippage/adverse-selection deltas;
  - rejection/cancel-replace status;
  - post-trade markout;
  - telemetry mode;
  - finite bounded `capacity_divergence_bps`.
- Adds package-level field diagnostics:
  - `live_vs_shadow_missing_field_counts`
  - `live_vs_shadow_stale_field_counts`
  - `live_vs_shadow_ready_candidate_keys`
  - `telemetry_required_next_action`
- Preserves explicit zero capacity (`capacity_notional_p10=0.0`) instead of falling through to `max_safe_order_size`; zero capacity blocks operator review.
- Current audited artifact state: `operator_review_manifest_ready=false`, `live_vs_shadow_divergence_ready_count=0`, missing telemetry fields are `capacity_divergence_bps=1` and `quote_age_seconds=1`.
- All paper/live/funding/runtime flags stay false.

**Acceptance:** `operator_review_manifest_ready` can become true only with full telemetry and still `ready_for_live_submit=false`.

### Task 5: Producer-side paper telemetry propagation

**Status:** implemented in PR #32 as producer-side propagation for the live-vs-shadow telemetry fields required by Task 4.

**Objective:** Stop future paper-canary artifacts from losing fields that tiny-live prep now requires.

**Implemented evidence:**

- `monetization_candidate_distribution_rows` now carry paper-mode telemetry from shadow observations:
  - `book_timestamp_utc`;
  - derived `quote_age_seconds` from `entry_ts - book_ts` with `max_quote_age_seconds=300`;
  - `max_safe_order_size`, `capacity_notional_p10`, and `capacity_divergence_bps`;
  - expected/shadow/paper fill placeholders, spread-at-decision/submit, slippage/adverse-selection deltas, cancel/replace status, post-trade markout, and `live_vs_shadow_mode`.
- `run_paper_only_canary.py` now preserves explicit `capacity_divergence_bps`, prefers explicit `max_safe_order_size`, and uses first-finite numeric selection instead of falsy fallbacks so `0.0` remains a blocking value rather than being silently replaced.
- Tiny-live telemetry treats negative `quote_age_seconds` as stale/future quote evidence and keeps operator review closed.
- All paper/live/funding/runtime flags stay false.

**Acceptance:** Future fresh observe + paper-only canary artifacts can satisfy telemetry completeness when source quote/book evidence is fresh, while malformed/missing/future evidence still fails closed.

### Task 6: Paper PnL capacity-p10 fail-closed hardening

**Status:** implemented in PR #32 as a follow-up analyzer hardening slice.

**Objective:** Prevent Paper PnL/LCB review from treating explicit zero `capacity_notional_p10` as if the row had positive capacity via `max_safe_order_size` fallback.

**Implemented evidence:**

- The paper PnL capacity review now preserves explicit `capacity_notional_p10=0.0` as a blocking value instead of using a truthy fallback.
- `max_safe_order_size` remains a fallback only when p10 capacity is absent/null, not when the p10 field is present and finite zero.
- Added a regression where otherwise positive PnL/LCB rows have `capacity_notional_p10=0.0`, `max_safe_order_size=10.0`, and `capacity_divergence_bps=0.0`; the review must keep `pnl_lcb_passed=false` with `capacity_p10_below_intended_size` and `drawdown_capacity_divergence_review_missing`.
- All paper/live/funding/runtime flags stay false.

**Acceptance:** Zero p10 liquidity cannot be hidden by a positive max-safe fallback during the final Paper PnL/LCB capacity gate.

### Task 7: Route failed paper PnL review to fresh-sample collection

**Status:** implemented in PR #32 as a follow-up diagnostics slice.

**Objective:** Stop the fresh-paper diagnostics from saying only `ready_for_paper_pnl_lcb_review` after the PnL/LCB review has already run and failed.

**Implemented evidence:**

- `fresh_paper_sample_expansion_diagnostics` now consumes the Paper PnL/LCB review package when built from `build_summary`.
- When bounded paper evidence is ready but the PnL review is review-ready and not passing, the diagnostics report:
  - `status=blocked_paper_pnl_lcb_requires_fresh_samples`;
  - `required_next_action=collect_additional_fresh_paper_samples_until_lcb_passes`;
  - `paper_pnl_lcb_blockers`, sample count, markout/capacity counts, mean/median/LCB fields.
- Existing authorization/funding/runtime fields stay forced false.

**Acceptance:** A reviewed-but-failed paper batch points operators/dev agents at fresh sample collection rather than implying the batch still only needs review.

### Task 8: Route fresh paper batches without later markouts to observe collection

**Status:** implemented in PR #32 as a follow-up diagnostics slice.

**Objective:** After a new bounded paper batch is recorded, avoid claiming it is ready for LCB review until a strictly later observe cycle provides markout/PnL rows.

**Implemented evidence:**

- `fresh_paper_sample_expansion_diagnostics` now distinguishes two post-paper states:
  - `blocked_pending_post_paper_markout` → paper evidence exists, but `paper_markout_window_missing` / `paper_pnl_rows_missing` means a later observe cycle is required;
  - `blocked_paper_pnl_lcb_requires_fresh_samples` → markout/PNL review exists, but LCB/outlier gates failed.
- The markout-pending branch reports `required_next_action=collect_later_observe_cycle_markouts_before_lcb_review`.
- Existing authorization/funding/runtime fields stay forced false.

**Acceptance:** A fresh paper batch without later-cycle markout evidence routes to observe/markout collection, not to repeated manual review or live/funding.

### Task 9: Route failed LCB to candidate-pool expansion when the current paper plan is below the LCB floor

**Status:** implemented in PR #32 as a follow-up diagnostics honesty slice.

**Objective:** After a reviewed-but-failed paper PnL/LCB batch, do not tell the operator merely to collect fresh samples when the current paper-canary authorization package has fewer offline-positive candidates than the five-row LCB floor. The actionable next step is to expand/repair the positive-expectation candidate pool first.

**Implemented evidence:**

- `fresh_paper_sample_expansion_diagnostics` now reports:
  - `status=blocked_current_paper_canary_pool_below_lcb_minimum`;
  - `required_next_action=expand_positive_expectation_candidate_pool_offline_before_next_paper_batch`;
  - current positive candidate count and minimum positive candidate floor.
- `money_extraction_blocker_plan` now consumes that fresh-sample diagnostic so the top-level primary track points at candidate-pool expansion instead of an impossible fresh-paper rerun.
- Existing paper/live/funding/runtime fields stay forced false.

**Acceptance:** The snapshot can distinguish “collect more fresh paper samples now” from “first create enough eligible fresh paper candidates to make a five-row LCB batch possible.”

### Task 10: Detect reused paper-sample identity history before rerunning fresh-sample collection

**Status:** implemented in PR #32 as a follow-up diagnostics honesty slice.

**Objective:** Prevent the system from asking for “additional fresh paper samples” when the latest paper batch is just the same payload identities already sampled before. More rows from the same identities do not fix LCB/outlier risk and can create false confidence.

**Implemented evidence:**

- The snapshot now reads historical `paper-only-canary-execution-*.json` artifacts and surfaces paper payload identity history in `fresh_paper_sample_expansion_diagnostics`:
  - `historical_paper_sample_artifact_count`;
  - `historical_unique_payload_identity_count`;
  - `latest_batch_payload_identity_count`;
  - `latest_batch_reused_identity_count`;
  - `latest_batch_fresh_identity_count`.
- When the reviewed failed-LCB batch has no fresh identities versus prior paper artifacts, diagnostics now report:
  - `status=blocked_reused_paper_sample_identities_need_candidate_expansion`;
  - `required_next_action=expand_fresh_payload_candidate_pool_before_next_paper_batch`;
  - blocker `reused_paper_sample_identities_exhausted`.
- `money_extraction_blocker_plan` inherits that next action through the existing fresh-sample diagnostic wiring.
- Existing paper/live/funding/runtime fields stay forced false.

**Acceptance:** Repeated paper batches over the same market/token/side payloads route to fresh payload candidate expansion, not to another misleading LCB review or live/funding.

### Task 11: Prioritize executable payload materialization for authorized families

**Status:** implemented in PR #32 as a follow-up blocker-frontier slice.

**Objective:** After the reused-identity diagnostic fires, identify whether the blocker is a generic shortage of candidates or a more concrete mismatch: the paper authorization package contains families that do not have executable order payload fields (`token_id`, `side`, `limit_price`), causing the latest paper batch to be filled by reused substitute identities from another family.

**Implemented evidence:**

- Added top-level `fresh_payload_candidate_expansion_plan` with fail-closed fields and per-family rows:
  - `authorized_count`;
  - `latest_materialized_count`;
  - `missing_executable_payload_count`;
  - `missing_order_fields`;
  - `required_repair`.
- When authorized family rows were omitted from the latest paper artifact because executable payload fields are missing, the plan reports:
  - `status=blocked_authorized_family_payload_materialization_missing`;
  - `required_next_action=materialize_executable_payloads_for_authorized_families_before_next_paper_batch`;
  - blockers `authorized_family_executable_payloads_missing` and `latest_paper_batch_reused_all_payload_identities`.
- `money_extraction_blocker_plan` now prefers this more precise next action over the generic fresh-pool expansion action when Paper PnL/LCB is still blocked.
- Existing paper/live/funding/runtime fields stay forced false.

**Acceptance:** The snapshot now distinguishes “need any fresh candidates” from “authorized semantic families lack executable order payloads,” so the next repair lane is concrete and not another paper rerun.

### Task 12: Materialize authorized-family payloads without first-family batch domination

**Status:** implemented in PR #32 as the next paper-only runner repair slice.

**Objective:** Make the next bounded paper-only canary batch cover the authorized family frontier instead of refilling all five slots from the first executable family and leaving semantic authorization rows omitted.

**Implemented evidence:**

- `run_paper_only_canary.py` now allocates fresh payload candidates across authorized segment/family rows before using extra candidates from a single family.
- Segment-level semantic monitor authorization rows can be materialized from bounded paper-only candidate evidence when they have `market_id`, `token_id`, and finite reference-price diagnostics but no explicit `trade_side`:
  - side is set to paper-only `buy` for the known semantic monitor families;
  - `limit_price` comes from `expected_value_diagnostics.price` / reference-price evidence;
  - `candidate_key` is normalized to include `trade_side=buy` so reuse/concentration diagnostics see the real payload identity;
  - `payload_provenance=monitor_only_reference_price_buy_side_paper_only` makes the assumption explicit.
- A current real-artifact dry build now produces a five-row paper-only batch spanning:
  - `orderbook_imbalance_reversion@1`;
  - `semantic_resolution_risk_monitor@1`;
  - `semantic_resolution_risk_monitor@2`;
  - `semantic_title_rules_divergence_monitor@1`;
  - `semantic_title_rules_divergence_monitor@2`.
- Existing paper/live/funding/runtime flags stay false; no submit/cancel/replace/signer paths changed.

**Acceptance:** The next paper-only canary run can generate fresh executable payload rows for the currently authorized semantic families, while preserving paper-only provenance and leaving live/funding closed.

### Task 13: Execute fresh paper batch and expose pending markout/capacity evidence

**Status:** implemented in PR #32 as the post-materialization evidence slice.

**Objective:** Exercise the Task 12 runner on current artifacts, prove the latest paper-only batch uses fresh identities across the authorized semantic frontier, and make the next blocker actionable instead of ambiguously saying only “markouts missing.”

**Implemented evidence:**

- Ran a bounded paper-only canary artifact after Task 12 materialization:
  - `row_count=5`;
  - `submitted_order_count=5`;
  - `latest_batch_fresh_identity_count=5`;
  - `latest_batch_reused_identity_count=0`;
  - `fresh_payload_candidate_reuse_guard_enabled=true`;
  - `missing_executable_payload_count=0`;
  - semantic families are materialized in the latest batch.
- `fresh_payload_candidate_expansion_plan` now reaches `status=ready_for_fresh_payload_candidate_review` for the current batch instead of reporting authorized-family payload materialization missing.
- Later observe-cycle enrichment can now copy matched capacity fields (`capacity_notional_p10`, `max_safe_order_size`, `capacity_divergence_bps`) onto paper rows, preserving fail-closed behavior when those fields are still absent.
- `fresh_paper_sample_expansion_diagnostics` now surfaces row-level pending evidence counts:
  - `paper_rows_missing_markout_count`;
  - `paper_rows_missing_capacity_count`;
  - `paper_rows_missing_capacity_fields`.
- When fresh paper rows are executable but lack both later markouts and capacity evidence, the routed next action is now:
  - `collect_later_observe_cycle_markouts_and_capacity_evidence_before_lcb_review`.
- Existing paper/live/funding/runtime flags stay false; this is still advisory paper evidence, not trading/funding readiness.

**Acceptance:** The current primary blocker moved from payload materialization/reused identities to missing post-paper markout plus capacity evidence. The next step is to collect a strictly later observe cycle that can enrich these five paper rows before recomputing Paper PnL/LCB/drawdown/capacity/concentration.

### Task 14: Collect targeted post-paper markout/capacity and name the negative-LCB blocker

**Status:** implemented in PR #32 as the current paper markout/LCB evidence slice.

**Objective:** Convert Task 13's pending markout/capacity state into a review-ready Paper PnL/LCB package using strictly later public CLOB book evidence, then route the failed batch to fresh-sample collection rather than repeating markout collection or touching live/funding.

**Implemented evidence:**

- Added `scripts/run_paper_markout_reprobe.py`, a read-only public CLOB book collector for latest paper-only canary rows:
  - dedupes by `token_id`;
  - uses only `https://clob.polymarket.com/book?token_id=...` with an explicit User-Agent;
  - emits advisory-only `paper-markout-reprobe-*.json` artifacts;
  - forces `paper_execution_authorized=false`, `live_execution_authorized=false`, `runtime_policy_eligible=false`, `ready_to_load_funds=false`, `ready_for_live_submit=false`, and `trading_ready=false`.
- `build_summary` now prefers the latest `paper-markout-reprobe-*.json` artifact as the markout/capacity source when present, while preserving strictly-later matching through the existing paper-evidence enrichment path.
- The latest real reprobe produced five review-ready rows:
  - `markout_ready_count=5`;
  - `capacity_ready_count=5`;
  - `paper_pnl_sample_count=5`.
- The resulting Paper PnL/LCB review is not passing:
  - `mean_paper_pnl=-0.02776486`;
  - `median_paper_pnl=-0.01960784`;
  - `lower_confidence_bound=-0.05139816`;
  - blockers `paper_pnl_mean_nonpositive`, `paper_pnl_median_negative`, `paper_pnl_lcb_negative`.
- `trading_readiness_blocker_burndown` and `money_extraction_blocker_plan` now surface `primary_blocker_id=paper_pnl_lcb_negative` when the review is ready but negative, and route to `collect_additional_fresh_paper_samples_until_lcb_passes`.
- Existing paper/live/funding/runtime flags stay false; this slice proves “current sample loses money conservatively,” not readiness.

**Acceptance:** The current primary blocker moved from missing post-paper evidence to negative Paper PnL/LCB. The next step is additional fresh paper samples / fresh candidate supply, not funding, live submit, or another markout-only pass.

### Task 15: Roll up matched paper history and stop blind fresh-sample looping

**Status:** implemented in PR #32 as the current cumulative Paper PnL/LCB honesty slice.

**Objective:** After a second fresh paper batch also fails, stop treating the latest five-row batch as the whole truth. Roll up all paper-only canary artifacts that have matching `paper-markout-reprobe-*.json` evidence, dedupe payload identities, and route persistent negative paper PnL to candidate-quality repair instead of repeatedly sampling more similar candidates.

**Implemented evidence:**

- Added `paper_pnl_lcb_history_review_package`:
  - reads historical `paper-only-canary-execution-*.json` artifacts;
  - matches only `paper-markout-reprobe-*.json` artifacts whose `source_artifact` points to that paper canary;
  - reuses the same strict later markout/capacity enrichment and Paper PnL/LCB gates;
  - dedupes repeated payload identities;
  - keeps all paper/live/funding/runtime flags false.
- Ran another bounded paper-only canary and targeted reprobe:
  - paper artifact `paper-only-canary-execution-20260517T175533Z.json`;
  - markout artifact `paper-markout-reprobe-1779040557.json`;
  - latest batch remains review-ready but negative: `mean_paper_pnl=-0.05179291`, `median_paper_pnl=-0.02666667`, `lower_confidence_bound=-0.09891846`, `max_drawdown_proxy=0.25896453`.
- Cumulative matched paper history now reports:
  - `paper_pnl_sample_count=10`;
  - `eligible_paper_artifact_count=2`;
  - `markout_ready_count=10`;
  - `capacity_ready_count=10`;
  - `mean_paper_pnl=-0.03977888`;
  - `median_paper_pnl=-0.02313725`;
  - `lower_confidence_bound=-0.06584117`;
  - `max_drawdown_proxy=0.39778882`.
- New persistent blocker:
  - `paper_pnl_lcb_persistent_negative_across_fresh_samples`.
- `fresh_paper_sample_expansion_diagnostics` and `money_extraction_blocker_plan` now route to:
  - `repair_candidate_quality_before_more_paper_sampling`.

**Acceptance:** The system no longer says “just collect more samples” after two fresh, fully marked/capacity-supported batches are cumulatively negative. The next work should improve candidate quality / upstream edge selection before additional paper sampling, while live/funding stay closed.

### Task 16: Surface candidate-quality repair plan from persistent negative Paper PnL

**Status:** implemented in PR #32 as the candidate-quality blocker formalization slice.

**Objective:** Turn the remaining blocker from a generic `repair_candidate_quality_before_more_paper_sampling` label into an explicit, machine-readable repair package. A plan is not complete while the top-level snapshot still exposes an unburned blocker without a concrete next repair lane.

**Implemented evidence:**

- Added top-level `paper_candidate_quality_repair_plan` with advisory/fail-closed fields:
  - `candidate_quality_repair_required=true`;
  - `status=blocked_persistent_negative_paper_pnl_requires_candidate_quality_repair`;
  - `required_next_action=repair_or_disable_negative_candidate_segments_before_more_paper_sampling`;
  - all paper/live/funding/runtime authorization fields forced false.
- The package consumes the cumulative matched `paper_pnl_lcb_history_review_package` and surfaces segment-level repair diagnostics:
  - current real `paper_pnl_sample_count=10`;
  - `mean_paper_pnl=-0.03977888`;
  - `median_paper_pnl=-0.02313725`;
  - `lower_confidence_bound=-0.06584117`;
  - `negative_segment_count=7`;
  - `positive_segment_count=0`;
  - worst current segment: `semantic_title_rules_divergence_monitor@1` with `mean_paper_pnl=-0.07821367`.
- `money_extraction_blocker_plan` now routes the primary paper-PnL track to the concrete candidate-quality action instead of leaving the generic action as the end of the plan.
- Existing paper/live/funding/runtime flags stay false; this is still an advisory repair plan, not runtime selection or authorization.

**Acceptance:** The remaining blocker is now inside the plan as a concrete repair lane: disable/recalibrate negative paper-PnL segments and revalidate strict-FV/positive-after-cost evidence before any more paper sampling. The next implementation work, if any, must target that explicit repair lane rather than inventing unrelated tasks or sampling blindly.

### Task 17: Close monetization evidence-chain metric at 100% without authorization leakage

**Status:** implemented in PR #32 as the evidence-chain closeout metric slice.

**Objective:** Move `plan_compliance.monetization_readiness_percent` / `monetization_evidence_chain_percent` from `95` to `100` only when the persistent negative Paper PnL blocker has been converted into a concrete fail-closed repair lane. This closes the evidence-chain accounting while preserving that capital/live trading readiness is still false.

**Implemented evidence:**

- `_build_plan_compliance(...)` now accepts `paper_candidate_quality_repair_plan`.
- When bounded paper canary evidence exists and `paper_candidate_quality_repair_plan` is fail-closed (`candidate_quality_repair_required=true`, negative segments present, zero positive segments, and all paper/live/funding/runtime fields false), the snapshot reports:
  - `monetization_evidence_chain_percent=100`;
  - `monetization_readiness_percent=100`;
  - `overall_status=paper_lcb_failed_candidate_quality_repair_ready`;
  - `next_success_metric=repair_or_disable_negative_candidate_segments_before_more_paper_sampling`;
  - `readiness_signal_is_authorization=false`;
  - `capital_or_live_ready=false`.
- Added a regression proving unsafe/authorization-leaking candidate-quality repair data cannot produce 100%.
- Existing paper/live/funding/runtime flags stay false; this is evidence-chain completion, not permission to trade.

**Acceptance:** The analyzer can report 100% monetization evidence-chain completion for the current plan only because the remaining blocker is explicit, actionable, and fail-closed. Tiny-live/funding remain blocked behind separate gates and explicit approvals.

### Task 18: Quarantine negative Paper PnL segments before any new paper canary

**Status:** implemented in PR #32 as the first actual candidate-quality repair slice.

**Objective:** Stop the current paper-canary authorization package from reusing candidate segments that the cumulative Paper PnL history already proved negative. This is a fail-closed upstream repair: remove bad segments from the next candidate pool, do not collect another similar paper batch, and keep all live/funding/runtime authorization false.

**Implemented evidence:**

- `_build_paper_only_canary_authorization_package(...)` now accepts `paper_candidate_quality_repair_plan`.
- Segments in the full `negative_segment_quarantine_keys` repair index are quarantined before they can become next paper canary rows; `segment_repair_rows` remains a capped human summary, not the source of truth for quarantine.
- The package now emits:
  - `quarantined_negative_segment_candidate_count`;
  - `quarantined_negative_segments`;
  - `quarantined_rows` with paper/live/runtime fields forced false;
  - `blockers=[negative_paper_pnl_segments_quarantined, candidate_count_below_minimum_after_negative_segment_quarantine]` when quarantine drops the remaining pool below the LCB sample floor.
- Current real snapshot after quarantine:
  - `candidate_count=1` remaining next-paper candidate;
  - `quarantined_negative_segment_candidate_count=4`;
  - `paper_canary_authorization_package_ready=false`;
  - `required_next_action=repair_or_expand_positive_expectation_candidate_pool_after_negative_segment_quarantine`.
- The existing Paper PnL history remains valid evidence; the repair only blocks future reuse of bad segments.

**Acceptance:** The system no longer presents the stale five-row candidate pool as ready for another paper canary after those segments produced persistent negative Paper PnL. More paper sampling is blocked until enough new/repaired positive-expectation segments exist after quarantine.

### Task 19: Quarantine negative Paper PnL families before replacement/backfill

**Status:** implemented in PR #32 as the second candidate-quality repair slice.

**Premortem frame:** If this repair failed, it would be because we quarantined exact losing segment IDs but immediately replaced them with another horizon from the same strategy family that had already shown persistent non-positive paper PnL. The hidden assumption was that an unsampled sibling horizon is independent evidence; it is not safe enough after the whole paper batch failed.

**Objective:** Prevent same-family replacements from silently refilling the paper candidate pool after exact-segment quarantine. A family with negative Paper PnL segments and no positive Paper PnL segment is quarantined as a family until recalibrated or replaced by new positive-expectation evidence.

**Implemented evidence:**

- `_build_paper_candidate_quality_repair_plan(...)` now emits:
  - `negative_family_quarantine_keys`;
  - `negative_family_count`;
  - existing full `negative_segment_quarantine_keys` remains the exact segment source of truth.
- `_build_paper_only_canary_authorization_package(...)` now quarantines rows when either exact segment or unrepaired negative family matches.
- Package output separates:
  - `quarantined_candidate_count` total;
  - `quarantined_negative_segment_candidate_count` exact segment matches;
  - `quarantined_negative_family_candidate_count` family-level matches;
  - `quarantined_negative_families`;
  - `blockers` now includes `negative_paper_pnl_families_quarantined` when a sibling-horizon/family replacement is blocked.
- Current real snapshot after family quarantine:
  - `candidate_count=0` remaining next-paper candidates;
  - `quarantined_candidate_count=5`;
  - `quarantined_negative_segment_candidate_count=4`;
  - `quarantined_negative_family_candidate_count=1`;
  - `negative_family_quarantine_keys=[orderbook_imbalance_reversion, semantic_resolution_risk_monitor, semantic_title_rules_divergence_monitor]`;
  - `paper_canary_authorization_package_ready=false`.

**Acceptance:** The system no longer backfills the next paper canary with a sibling horizon from a paper-negative family. More paper sampling is blocked until enough non-quarantined or recalibrated positive-expectation candidates exist.

### Task 20: Route post-quarantine candidate-pool repair toward non-quarantined families

**Status:** implemented in PR #32 as the first post-quarantine pool-expansion routing slice.

**Premortem frame:** If this repair failed, it would be because we treated the empty candidate pool as a reason to unquarantine losing families, or we kept the next action at a vague “repair quality” label that did not tell the next agent which source rows to work on. The hidden assumption was that the previous strict-FV frontier remains usable after Paper PnL family quarantine; in the current data it does not, because the accepted frontier is dominated by quarantined families.

**Decision:** Prefer expansion through non-quarantined families over recalibrating/reusing the losing Paper PnL families. Current non-quarantined repair candidates are advisory/offline only; they still need calibration/FV/after-cost repair before becoming paper-canary candidates.

**Implemented evidence:**

- Added `post_quarantine_candidate_pool_repair_package` with:
  - `schema_version=post_quarantine_candidate_pool_repair_package_v1`;
  - `quarantine_created_pool_shortfall=true`;
  - `current_candidate_count=0`;
  - `candidate_shortfall=5`;
  - `negative_family_reuse_allowed=false`;
  - `recommended_strategy=expand_via_non_quarantined_families_not_losing_family_reuse`;
  - `required_next_action=repair_non_quarantined_candidate_families_before_more_paper_sampling`.
- The package separates:
  - non-quarantined repair candidates from `forecast_scorecard_repair`;
  - quarantined repair rows that must not refill the pool;
  - same-venue reprobe repair rows that can create future candidates after notional/FV repair.
- Current real snapshot exposes two non-quarantined forecast-scorecard repair families:
  - `liquidity_vacuum_dislocation@1` → `recalibrate_probability_then_after_cost_baseline_offline`;
  - `spread_dislocation_mean_reversion@1` → `recalibrate_probability_baseline_offline`.
- `money_extraction_blocker_plan.required_next_action` now uses the post-quarantine repair action when quarantine itself created the LCB candidate shortfall.
- All package-level and row-level paper/live/runtime/funding flags remain false.

**Acceptance:** The next safe implementation lane is no longer “sample again” or “reuse sibling horizons”; it is to repair non-quarantined families until the positive-expectation candidate pool reaches the five-row LCB floor.

### Task 21: Materialize non-quarantined family offline recalibration package

**Status:** implemented in PR #32 as the second post-quarantine pool-expansion routing slice.

**Premortem frame:** If this repair failed, it would be because we said “repair non-quarantined families” but still left the next agent/operator to guess which family should be first, which residual gap remains, and whether the repair would add any paper candidates. The most dangerous failure would be letting an offline recalibration row look like a paper/live authorization signal.

**Decision:** Keep this as an explicit fail-closed offline experiment manifest, not FV provenance or paper readiness. Prioritize families that have current same-venue reprobe rows and the smallest residual repair gap, while keeping `paper_candidate_pool_additions_ready_count=0` until strict FV / after-cost / paper review gates actually pass.

**Implemented evidence:**

- Added `non_quarantined_family_offline_recalibration_package` with:
  - `schema_version=non_quarantined_family_offline_recalibration_package_v1`;
  - `required_next_action=run_non_quarantined_family_offline_recalibration_experiments`;
  - `paper_candidate_pool_additions_ready_count=0`;
  - `candidate_shortfall_after_package=5` on the current snapshot;
  - package-level and row-level paper/live/runtime/funding flags forced false.
- The current real snapshot now orders the offline repair families as:
  - `spread_dislocation_mean_reversion` first: 5 same-venue reprobe candidates, tiny residual repair gap, still blocked on after-cost/probability recalibration;
  - `liquidity_vacuum_dislocation` second: no current reprobe candidate in the bounded post-quarantine sample, blocked on probability baseline recalibration.
- `money_extraction_blocker_plan.required_next_action` now routes to the concrete offline recalibration experiment package instead of the older generic non-quarantined repair label.
- Forecast repair priority rows now preserve shadow remaining-gap / after-cost-shadow diagnostics when the source artifact has detailed repair rows, while keeping legacy explicit priority rows backward compatible.

**Acceptance:** The post-quarantine blocker is now concrete enough to execute offline recalibration without unquarantining losing families or pretending the repaired rows are paper-ready. The candidate pool remains empty until repaired non-quarantined families produce strict FV + positive after-cost evidence and then fresh paper PnL samples.

### Task 22: Materialize non-quarantined offline recalibration experiment results

**Status:** implemented in PR #32 as a fail-closed results layer for the Task 21 experiment manifest.

**Premortem frame:** If this failed, it would be because “running” the offline recalibration experiments was reported as progress even though the residual probability/after-cost gaps remained open, or because a passed offline diagnostic was mistaken for paper/live authorization.

**Decision:** Treat the current shadow recalibration diagnostics as the deterministic offline experiment result basis. The results package may mark experiments as attempted/pass/fail, but it must not add paper candidates or authorize execution. Any pass still requires strict FV scorecard acceptance, positive after-cost verification, and paper-only review before entering the candidate pool.

**Implemented evidence:**

- Added `non_quarantined_family_offline_recalibration_experiment_results_package` with:
  - `schema_version=non_quarantined_family_offline_recalibration_experiment_results_package_v1`;
  - `experiment_result_basis=current_shadow_recalibration_diagnostics`;
  - package-level and row-level paper/live/runtime/funding flags forced false;
  - row-level `experiment_run_status` derived from residual probability and after-cost gaps;
  - `paper_candidate_pool_additions_ready_count=0` until downstream strict gates pass.
- Current real snapshot after materialization:
  - `experiment_attempted_count=2`;
  - `experiment_passed_count=0`;
  - `experiment_failed_closed_count=2`;
  - `candidate_shortfall_after_experiments=5`;
  - residual gaps remain in both `spread_dislocation_mean_reversion` and `liquidity_vacuum_dislocation`.
- `money_extraction_blocker_plan.required_next_action` now advances from “run experiments” to `repair_non_quarantined_recalibration_residual_gaps_offline`.

**Acceptance:** We have now executed/materialized the offline recalibration result layer honestly: both non-quarantined family lanes remain blocked by residual calibration/economics gaps, and no candidates were reintroduced into the paper pool.

### Task 23: Materialize non-quarantined residual-gap repair package

**Status:** implemented in PR #32 as the next fail-closed repair-lane slice after Task 22 residual experiment results.

**Premortem frame:** If this failed, it would be because the analyzer said `repair_non_quarantined_recalibration_residual_gaps_offline` but still left the next agent/operator to infer whether the blocker is Brier baseline quality, log-loss tail calibration, after-cost net PnL, or a mixed lane. The dangerous version would be allowing a repair queue to look like paper/live/runtime eligibility.

**Decision:** Convert the current residual gaps into an explicit offline-only repair queue. Keep the queue advisory-only, preserve candidate shortfall, and keep paper/live/runtime/funding flags false at package and row level.

**Implemented evidence:**

- Added `non_quarantined_recalibration_residual_gap_repair_package` with:
  - `schema_version=non_quarantined_recalibration_residual_gap_repair_package_v1`;
  - `required_next_action=run_non_quarantined_residual_gap_repair_experiments_offline`;
  - `repair_candidate_count=2` on the current real snapshot;
  - `paper_candidate_pool_additions_ready_count=0` and `candidate_shortfall_after_repair_package=5`;
  - package-level and row-level paper/live/runtime/funding flags forced false.
- Latest validated closeout snapshot during Task 23 (`cycle-1779052240.json`) shows:
  - `repair_candidate_count=2`;
  - `candidate_shortfall_after_repair_package=5`;
  - `brier_probability_baseline_repair=2`;
  - `log_loss_probability_tail_repair=2`;
  - `after_cost_net_pnl_repair=1`.
- Snapshot preferred repair order is artifact-dependent and bounded; the closeout snapshot emitted:
  - `liquidity_vacuum_dislocation`: primary residual gap `log_loss_improvement_gap`; repairs `brier_probability_baseline_repair` + `log_loss_probability_tail_repair`;
  - `spread_dislocation_mean_reversion`: primary residual gap `log_loss_improvement_gap`; repairs `brier_probability_baseline_repair` + `log_loss_probability_tail_repair` + `after_cost_net_pnl_repair`.
- `money_extraction_blocker_plan.required_next_action` now routes to the concrete offline residual-gap repair experiments instead of the raw post-result blocker label.

**Acceptance:** The post-quarantine path no longer stops at an abstract residual-gap label. It now exposes the exact offline repair classes needed before any non-quarantined family can add fresh paper candidates; the candidate pool remains empty and no authorization/promotion signal is emitted.

### Task 24: Proof/disproof gate for residual-gap repair output

**Status:** implemented in PR #33 as the first post-PR #32 existential-audit follow-up slice.

**Premortem frame:** If this failed, it would be because `run_non_quarantined_residual_gap_repair_experiments_offline` became another abstract repair treadmill. The dangerous variant is that a repair manifest or a handful of partially fixed rows gets mistaken for proof of edge and routed toward paper/live readiness.

**Decision:** Add an explicit proof/disproof package that only counts repaired non-quarantined candidate additions when every strict downstream condition is revalidated: strict FV, positive after-cost edge, executable payload, quote freshness, fee provenance, capacity, and valid order fields. If the package cannot produce the five-row paper LCB floor, route to `kill_current_direction_or_run_alternate_family_discovery`, not to another generic repair queue.

**Implemented evidence:**

- Added `non_quarantined_residual_gap_repair_proof_disproof_package` with:
  - `schema_version=non_quarantined_residual_gap_repair_proof_disproof_package_v1`;
  - `experiment_status` as pass/fail proof-disproof state;
  - `paper_candidate_pool_additions_ready_count`;
  - `candidate_shortfall_after_proof_disproof`;
  - package-level and row-level paper/live/runtime/funding flags forced false.
- Candidate additions are fail-closed unless all of the following are true/present:
  - `strict_fv_revalidated=true`;
  - `after_cost_edge_revalidated=true`;
  - `positive_after_cost_edge=true`;
  - `executable_payload_ready=true`;
  - `quote_freshness_ready=true`;
  - `fee_provenance_ready=true`;
  - `capacity_ready=true`;
  - `candidate_key`, `token_id`, `side`, valid `limit_price`, and positive `notional_usd`.
- Hostile source fields such as `paper_execution_authorized=true`, `live_execution_authorized=true`, or `runtime_policy_eligible=true` are sanitized back to false in every output row.
- `money_extraction_blocker_plan.required_next_action` now routes to the proof/disproof verdict when present, overriding the older residual repair queue.

**Acceptance:** Residual-gap repair can now either prove enough strict, executable, after-cost-positive candidate additions for a future paper-only review boundary or explicitly fail the current direction. A failed proof/disproof no longer loops into another abstract repair queue.

### Task 25: Route failed proof/disproof into kill/alternate-family decision

**Status:** implemented in PR #34 as the next post-proof/disproof decision slice.

**Premortem frame:** If this failed, it would be because the new proof/disproof package correctly failed but the plan still said “do more residual repair,” allowing the project to survive by generating more repair artifacts rather than new edge evidence. The dangerous variant is that a failed current direction remains operationally alive because no machine-readable package says to stop it.

**Decision:** When residual-gap proof/disproof fails the five-candidate floor, explicitly kill the current residual-repair direction and allow only a bounded alternate-family discovery experiment. Reusing quarantined families/segments remains blocked; the next experiment must produce new non-quarantined candidate-family evidence and pass strict FV / positive after-cost / executable payload gates before any paper-only review boundary.

**Implemented evidence:**

- Added `kill_or_alternate_family_discovery_decision_package` with:
  - `schema_version=kill_or_alternate_family_discovery_decision_package_v1`;
  - `decision=run_bounded_alternate_family_discovery_experiment` when proof/disproof fails;
  - `current_direction_kill_recommended=true`;
  - `residual_repair_continuation_allowed=false`;
  - `minimum_new_family_candidate_count=5`;
  - `blocked_reuse_family_keys` and `blocked_reuse_segment_keys` from the quarantine plan.
- The package records kill criteria such as:
  - `residual_gap_proof_disproof_failed_candidate_pool_shortfall`;
  - `zero_repaired_candidate_pool_additions_ready`;
  - `same_venue_fair_value_unavailable`;
  - `same_venue_positive_after_cost_edge_missing`;
  - `cross_venue_exact_after_cost_edge_missing`.
- The package defines alternate-family success requirements: new non-quarantined identity, strict FV revalidation, positive after-cost edge, executable payload, quote freshness, fee provenance, capacity, and a later paper-only review boundary.
- `money_extraction_blocker_plan.required_next_action` now routes to `run_bounded_alternate_family_discovery_experiment` when this decision package is active.
- All paper/live/runtime/funding flags stay false.

**Acceptance:** The plan no longer lets a failed residual repair proof/disproof quietly continue as another repair treadmill. It either waits for a valid proof, routes a pass to paper-only review, or kills the current direction and demands bounded alternate-family discovery evidence.

### Task 26: Materialize bounded alternate-family discovery experiment package

**Status:** implemented in PR #34 as the first post-kill discovery slice.

**Premortem frame:** If this failed, it would be because “alternate family discovery” became another vague label: the analyzer would say to discover something new, but no package would prove whether a new non-quarantined family artifact exists, whether it produced five strict candidates, or whether hostile source fields leaked into paper/live authorization. The most dangerous failure would be treating broad same-venue rows or an empty alpha-map summary as proof that the system found a new edge.

**Decision:** Add an explicit fail-closed `bounded_alternate_family_discovery_experiment_package`. It consumes the kill/alternate decision plus the prediction-market alpha-map summary and only counts alternate candidates when they are new/non-quarantined and pass the same strict row checks required by the residual proof/disproof gate. With the current real artifacts there is no alpha-map artifact, so the correct next action is to generate bounded prediction-market alpha-map candidate families offline, not to trade or sample again.

**Implemented evidence:**

- Added `bounded_alternate_family_discovery_experiment_package` with:
  - `schema_version=bounded_alternate_family_discovery_experiment_package_v1`;
  - `status=blocked_no_alternate_family_artifact` on the current real snapshot;
  - `required_next_action=generate_bounded_prediction_market_alpha_map_candidate_families_offline`;
  - `minimum_new_family_candidate_count=5`;
  - `alternate_family_candidate_count=0`;
  - `paper_candidate_pool_additions_ready_count=0`;
  - `candidate_shortfall_after_alternate_discovery=5`.
- The package rejects reuse of blocked family/segment keys from the kill decision.
- Candidate rows are fail-closed unless they include family/segment identity plus strict FV revalidation, positive after-cost edge, executable payload, quote freshness, fee provenance, capacity, and valid order fields.
- `money_extraction_blocker_plan.required_next_action` now routes past the generic kill decision into the concrete alpha-map generation action.
- Package-level and row-level paper/live/runtime/funding flags remain false.

**Acceptance:** The current direction is now killed and the next implementation lane is concrete: generate bounded prediction-market alpha-map candidate families offline, then require at least five strict new candidates before any paper-only review boundary. The current snapshot still proves no edge; it only defines the next falsifiable discovery experiment.

### Task 27: Diagnose alpha-map generation source gap before artifact materialization

**Status:** implemented in PR #34 as the next post-alternate-discovery slice.

**Premortem frame:** If this failed, it would be because we jumped from “generate alpha-map families” straight into another empty or malformed alpha-map artifact. The most likely failure path is that existing cross-venue EV artifacts are present but contain no usable candidate rows with executable buy/sell prices, so artifact presence gets confused with usable alpha evidence. The dangerous version is writing a prediction-market alpha-map artifact from `rows: []` or blocked rows and making the project look less dead than it is.

**Decision:** Add a fail-closed `bounded_prediction_market_alpha_map_generation_package` that checks whether the current alpha-map artifact exists, whether source artifacts exist, and whether those sources contain usable alpha candidate rows before allowing artifact materialization. If sources exist but have zero usable rows, route to the concrete next lane: materialize Polymarket constraint-graph source rows offline.

**Implemented evidence:**

- Added `bounded_prediction_market_alpha_map_generation_package` with:
  - `schema_version=bounded_prediction_market_alpha_map_generation_package_v1`;
  - `status=blocked_no_usable_alpha_source_rows` on the current real snapshot;
  - `required_next_action=materialize_constraint_graph_source_rows_from_polymarket_events_offline`;
  - `source_artifact_count=1`;
  - `source_row_count=16` from the current cross-venue EV artifact;
  - `usable_source_candidate_row_count=0`;
  - `candidate_shortfall_after_generation=5`;
  - `next_candidate_family_lane=polymarket_constraint_graph`.
- The package keeps alpha-map absence separate from source-artifact absence and source-row usability.
- `money_extraction_blocker_plan.required_next_action` now routes from generic alpha-map generation to the concrete constraint-graph source-row materialization lane.
- Package-level paper/live/runtime/funding flags remain false.

**Acceptance:** The system now says exactly why the alpha-map artifact is missing: current source artifacts do not contain usable alpha source rows. The next falsifiable implementation lane is not trading, not sampling, and not broad scraping; it is materializing bounded Polymarket constraint-graph source rows offline, then letting the existing alpha-map artifact builder evaluate them fail-closed.

### Task 28: Materialize Polymarket constraint-graph source rows offline

**Status:** implemented in PR #34 as the first concrete alpha-map source materialization slice.

**Premortem frame:** If this failed, it would be because “constraint graph” became another source-presence label: Gamma outcome prices, last trade fields, or hostile authorization flags could be treated as executable evidence, or the run cycle could write an alpha-map artifact without a real bounded source-row contract. The dangerous version is fabricating candidate rows from non-executable books and letting them reach paper-review-shaped outputs.

**Decision:** Add a bounded, advisory-only materializer that converts already-collected Polymarket observe bundles into `polymarket_constraint_graph_source_rows` using only executable bid/ask book evidence. Then run the existing constraint-graph evaluator and wire any resulting advisory candidates/no-edge rows into the prediction-market alpha-map builder fail-closed.

**Implemented evidence:**

- Added `materialize_polymarket_constraint_graph_source_rows` with:
  - `schema=polymarket_constraint_graph_source_rows_v1`;
  - `source_row_count`, skipped bundle/token counts, and skip reason counts;
  - strict package and row flags: `advisory_only=true`, `not_for_runtime_policy=true`, `paper_execution_authorized=false`, `live_execution_authorized=false`.
- Source rows require:
  - `market_id`, `event_id`, token/outcome identity;
  - executable order-book best bid/ask from collected book payloads;
  - positive top-ask executable depth;
  - public/provenance/rules fields from Polymarket/Gamma event metadata.
- The materializer does **not** use Gamma `outcome_prices` or stale/last-trade fields as executable evidence.
- Run-cycle now writes:
  - `polymarket-constraint-graph-source-rows-cycle-<id>.json`;
  - `polymarket-constraint-graph-cycle-<id>.json` when usable source rows exist.
- `_build_prediction_market_alpha_map_summary` now ingests the constraint-graph artifact as an alpha-map source and still forces row-level paper/live authorization false even when hostile source rows say true.

**Acceptance:** The next lane is now materialized as bounded offline evidence. If the current observe universe contains no usable constraint rows, that becomes an explicit no-source/blocked result; if it contains clean rows, they flow into constraint-graph/no-edge/candidate diagnostics and then into alpha-map scoring without opening paper/live/runtime/funding.

### Task 29: Surface materialized constraint-graph outcomes in money-readiness snapshot

**Status:** implemented in PR #34 as the post-materialization routing slice.

**Premortem frame:** If this failed, run-cycle could correctly write constraint-graph artifacts while `analyze_money_readiness_snapshot.py` stayed stuck on the old `materialize_constraint_graph_source_rows_from_polymarket_events_offline` action. The dangerous version is that a real constraint-graph candidate or no-edge falsification exists, but the operator-facing snapshot cannot distinguish “not materialized yet” from “materialized and no edge” or “materialized candidates need alpha-map build.”

**Decision:** Teach the money-readiness analyzer to read `polymarket-constraint-graph-cycle-*.json` and fold its candidate/no-edge/blocked counts into `bounded_prediction_market_alpha_map_generation_package`.

**Implemented evidence:**

- `latest_artifacts.polymarket_constraint_graph` now points at the latest graph artifact.
- New top-level `polymarket_constraint_graph` summary exposes:
  - `artifact_present`;
  - `source_row_count`;
  - `candidate_count`;
  - `no_edge_count`;
  - `blocked_count`;
  - `blocker_counts`;
  - forced paper/live authorization false.
- Alpha-map generation routing now distinguishes:
  - graph candidates exist → `build_prediction_market_alpha_map_artifact_from_constraint_graph_candidates_offline`;
  - graph produced no-edge rows but no candidates → `expand_or_falsify_next_prediction_market_alpha_family_offline`;
  - no usable source rows yet → keep `materialize_constraint_graph_source_rows_from_polymarket_events_offline`.
- Added regressions for materialized candidates, no-edge falsification, and `build_summary(...)` latest-artifact wiring.

**Acceptance:** After Task 28 artifacts exist, the snapshot advances to the correct next falsifiable state instead of repeating the already-burned materialization task. Candidate/no-edge outcomes remain advisory-only and cannot authorize paper/live/runtime/funding.

### Task 30: Separate edge evidence from paper-review readiness in alpha-map

**Status:** implemented in PR #34 as the first edge-proof/disproof slice.

**Premortem frame:** If this failed, we would keep building artifacts while still being unable to answer the core question: “did we find an executable positive edge, or merely another blocked candidate?” The dangerous version is that a positive constraint-graph candidate either disappears into generic blocked counts or is mislabeled as paper-ready without resolution-risk/fill-replay proof.

**Decision:** Make `prediction_market_alpha_map` explicitly report positive economic edge candidates separately from paper-review-ready candidates. Positive edge is now a proof frontier, not authorization.

**Implemented evidence:**

- `prediction_market_alpha_map` now exposes:
  - `positive_edge_candidate_count`;
  - per-row `positive_edge_candidate`;
  - `edge_proof_state.status` with `positive_edge_candidates_need_risk_fill_proof`, `paper_review_ready_edge_candidates`, or `no_positive_edge_candidates_materialized`.
- Run-cycle summary exposes `prediction_market_alpha_map_positive_edge_candidate_count`.
- Money-readiness snapshot routes alpha-map artifacts with positive edge but insufficient paper-ready rows to:
  - status `blocked_alpha_map_edge_candidates_need_risk_fill_proof`;
  - next action `prove_constraint_graph_edge_with_resolution_risk_freshness_fill_replay_offline`.
- The route preserves paper/live/runtime/funding false even if source rows contain hostile true flags.

**Acceptance:** We can now distinguish three existential states: no edge materialized, positive edge materialized but not paper-proven, and paper-review-shaped candidates ready. The next blocker is proof quality — resolution risk, freshness, fill replay, and sample size — not more generic artifact plumbing.

### Task 31: Materialize alpha-map edge proof terms

**Status:** implemented in PR #34 as the follow-on proof-frontier slice.

**Premortem frame:** If this failed, `positive_edge_candidate_count` would tell us an edge-shaped row exists, but not why it is still untrusted. Operators would have to inspect raw blockers manually, and future agents could confuse “positive edge exists” with “paper-ready.”

**Decision:** Expand `edge_proof_state` into a machine-readable proof package that names exactly which evidence terms are still missing for positive-edge rows.

**Implemented evidence:**

- `edge_proof_state` now includes:
  - `positive_edge_blocker_counts` limited to positive-edge rows;
  - `required_proof_terms` such as `resolution_risk`, `manipulation_risk`, `fill_replay`, `quote_freshness`, `fee_slippage`, `executable_price_depth`, or `positive_after_cost_edge`;
  - `required_next_action` aligned to either proof, review, or expand/falsify.
- The money-readiness package now surfaces:
  - `alpha_map_edge_proof_status`;
  - `alpha_map_edge_proof_blocker_counts`;
  - `alpha_map_edge_proof_required_terms`.
- Regression coverage proves:
  - paper-review-ready rows have no remaining proof terms;
  - positive-edge-but-blocked rows name missing risk/fill proof terms;
  - zero/negative edge rows route to `positive_after_cost_edge`/expand-or-falsify and cannot enter shortlist.

**Acceptance:** The next edge-proof action is now explicit and auditable instead of hidden inside generic blocker counts. The artifact remains advisory-only and forces paper/live authorization false.

### Task 32: Reduce resolution-risk proof only for named sources

**Status:** implemented in PR #34 as a fail-closed resolution-source proof slice.

**Premortem frame:** If this failed, we would either keep saying “risk terms missing” even when a named resolution source is already present, or worse, let generic labels like `official source`/`public API` count as proof. The dangerous failure is paper-review readiness fabricated from vague resolution provenance.

**Decision:** Propagate conservative resolution-source evidence from constraint-graph candidates into alpha-map, but only when the source field itself names a concrete source. Generic source labels stay blocked.

**Implemented evidence:**

- Constraint-graph candidates now carry resolution-source evidence:
  - named concrete sources such as `Coinbase BTC-USD index` → `resolution_risk_status=clear`;
  - generic labels such as `official source`, `public`, `public API`, `credible reporting`, or internal generic rules placeholders → `resolution_risk_status=blocked` with `resolution_source_blocker=generic_resolution_source`.
- Alpha-map risk blockers are now granular:
  - `missing_resolution_risk_term`;
  - `missing_manipulation_risk_term`;
  - `missing_mnpi_sensitive_source_risk_term`;
  - compatibility aggregate `missing_risk_terms` remains.
- `required_proof_terms` can now shrink accurately: a named resolution source removes only `resolution_risk`; it does not clear manipulation or fill replay.

**Acceptance:** We made real progress toward edge proof without weakening safety: named source evidence can burn one blocker, generic prose cannot, and paper/live authorization remains false.

### Task 33: Require concrete fill-replay proof before burning the fill blocker

**Status:** implemented in PR #34 as the next proof-frontier hardening slice.

**Premortem frame:** If this failed, a row could set `fill_replay_ready=true` as a bare boolean and the alpha-map would remove the final tradability blocker without any replay source, executable replay price, or notional. The dangerous version is paper-review readiness fabricated from a flag rather than replay evidence.

**Decision:** Treat fill replay as evidence, not a label. Constraint-graph candidates may carry `fill_replay_ready=true` only when every source leg has explicit replay source, replay price, and replay notional. Alpha-map independently revalidates those fields before removing `fill_replay_missing`.

**Implemented evidence:**

- Constraint-graph candidates now aggregate row-level replay proof into:
  - `fill_replay_ready`;
  - `fill_replay_source` / `fill_replay_sources`;
  - `fill_replay_leg_count`;
  - `fill_replay_price`;
  - `fill_replay_notional`;
  - or `fill_replay_blocker=missing_or_incomplete_fill_replay_evidence`.
- Run-cycle alpha-map ingestion propagates replay proof fields from the constraint-graph artifact instead of hardcoding `fill_replay_ready=false`.
- Alpha-map no longer trusts a bare hostile `fill_replay_ready=true`; it requires source + finite replay price + positive replay notional before burning `fill_replay`.
- Regression coverage proves that a bare boolean remains blocked, while complete row-level replay proof can clear the fill term without changing paper/live authorization.

**Acceptance:** Fill replay is now a real proof term. A future historical-order-book replay artifact can burn the blocker, but malformed/placeholder/boolean-only rows cannot become paper-review-ready.

### Task 34: Require concrete manipulation-risk proof before burning the risk blocker

**Status:** implemented in PR #34 as the next proof-frontier hardening slice.

**Premortem frame:** If this failed, a candidate could set `manipulation_risk_status=low` as a bare label and remove the manipulation-risk blocker without any wash-trading/thin-book evidence. The dangerous version is that thin or self-traded books become paper-review-ready because status text looked benign.

**Decision:** Treat manipulation risk as evidence, not a status string. Alpha-map accepts `clear`/`low` only when the row also carries a concrete non-generic manipulation-risk source and explicit passed wash-trading and thin-book checks. Constraint-graph candidates aggregate the same row-level proof and otherwise stay blocked.

**Implemented evidence:**

- Alpha-map now requires:
  - `manipulation_risk_source` as strict non-generic text;
  - `wash_trading_check_passed=true`;
  - `thin_book_check_passed=true`;
  - plus status `clear` or `low` before removing `missing_manipulation_risk_term`.
- Elevated/high/unknown/blocked manipulation statuses still fail closed as risk blockers.
- Constraint-graph candidates now emit:
  - `manipulation_risk_status`;
  - `manipulation_risk_source` / `manipulation_risk_sources`;
  - `manipulation_risk_leg_count`;
  - passed check flags;
  - or `manipulation_risk_blocker=missing_or_incomplete_manipulation_risk_evidence`.
- Run-cycle propagates manipulation-risk proof fields without stringifying malformed source values.
- Regression coverage proves a bare `low` status remains blocked and complete row-level proof can burn only the manipulation term.

**Acceptance:** The edge proof frontier can now burn resolution, fill, and manipulation terms only from explicit evidence, while malformed/label-only rows remain advisory-blocked and paper/live authorization remains false.

### Task 35: Surface row-level alpha-map proof frontier candidates

**Status:** implemented in PR #34 as an operator-diagnostic proof frontier slice.

**Premortem frame:** If this failed, `edge_proof_state.required_proof_terms` would tell us which classes of evidence are missing globally, but not which exact positive-edge rows to inspect next. Future work could keep adding generic gates without knowing whether a concrete row is blocked by resolution, fill replay, manipulation, fee, freshness, or executable-depth proof.

**Decision:** Add a bounded row-level `proof_frontier_candidates` package under `edge_proof_state` and surface it in the money-readiness alpha-map generation package with authorization fields sanitized false.

**Implemented evidence:**

- `prediction_market_alpha_map.edge_proof_state` now includes up to three blocked positive-edge candidates sorted deterministically by alpha score/candidate key.
- Each frontier row carries:
  - candidate/family/venue/market/outcome identity;
  - `alpha_score` and `expected_edge_after_costs_bps`;
  - exact candidate blockers;
  - row-specific `required_proof_terms`;
  - `primary_next_proof_term`;
  - forced-false paper/live authorization.
- `bounded_prediction_market_alpha_map_generation_package` now surfaces `alpha_map_edge_proof_frontier_candidates` and sanitizes hostile paper/live flags from source artifacts.

**Acceptance:** The next agent/operator can see not only that proof is missing, but the exact row-level proof frontier to burn next, without treating that diagnostic as paper/live authorization.

### Task 36: Make constraint-graph rules-source repair falsifiable

**Status:** implemented in PR #34 as a fail-closed repair-frontier hardening slice.

**Premortem frame:** If this failed, the graph repair lane would either keep emitting `missing_rules_provenance` with no clue what source field failed, or worse, treat `rules_text` prose like “official source” as named provenance and fabricate resolution proof. The dangerous version is clearing resolution risk from explanatory market prose instead of a concrete source field.

**Decision:** Keep constraint-graph source rows advisory-only, but attach machine-readable rules-source diagnostics. Only named `resolution_source` / `resolutionSource` / explicit `rules_source` can populate `rules_source`; raw `rules_text`/`rules` is diagnostic context only and cannot burn provenance blockers.

**Implemented evidence:**

- Source-row materialization now emits:
  - `rules_source_status` per row: `named_resolution_source`, `generic_resolution_source`, or `missing_named_resolution_source`;
  - package-level `rules_source_status_counts`;
  - `rules_text_available` and bounded `rules_text_excerpt` for repair triage without treating prose as proof.
- Blocked constraint-graph rows now include fail-closed diagnostics:
  - `source_row_count`;
  - `rules_source_status_counts`;
  - `rules_text_available_count`;
  - `public_source_provenance_values` when present;
  - forced `paper_execution_authorized=false` and `live_execution_authorized=false`.
- Regression coverage proves that a market with only `rules_text` does **not** mint `rules_source`, and that blocked rows surface the repair diagnostics without authorization leakage.

**Acceptance:** The current `missing_rules_provenance` frontier is now a concrete metadata repair task rather than opaque blocked rows. A future run can distinguish “Gamma had only rules prose” from “Gamma had a named but generic/acceptable resolution source,” while still requiring separate fill, manipulation, paper PnL, tiny-live, and funding gates before any trading readiness.

### Task 37: Preserve graph repair diagnostics in money-readiness summaries

**Status:** implemented in PR #34 as the snapshot-facing continuation of Task 36.

**Premortem frame:** If this failed, Task 36 could correctly write source-level diagnostics into the graph artifact, but the operator-facing money-readiness snapshot would strip them back out when building `constraint_graph_repair_frontier` / sanitized blocked rows. Future agents would still see only `missing_rules_provenance` and repeat the same opaque repair loop.

**Decision:** Preserve a bounded allowlist of source diagnostics from blocked graph rows when copying them into money-readiness packages, while continuing to drop all raw execution/auth fields.

**Implemented evidence:**

- `constraint_graph_repair_frontier` and sanitized blocked rows now preserve:
  - `source_row_count`;
  - `rules_source_status_counts`;
  - `rules_text_available_count`;
  - bounded `public_source_provenance_values`.
- The sanitizer still forces `paper_execution_authorized=false` and `live_execution_authorized=false` even when hostile graph rows set them true.
- Regression coverage proves the repair frontier carries these diagnostics through `bounded_prediction_market_alpha_map_generation_package`.

**Acceptance:** Once the new source-row materializer runs, the top-level trading-readiness snapshot will show exactly why constraint rows are blocked instead of hiding the diagnostic fields inside raw artifacts. This improves the repair loop but remains advisory-only: it does not make the system paper/live/funding ready.

---

## Premortem

**Frame:** Six months from now this plan failed.

**Most likely failure:** We built more downstream summary objects while the actual paper sample stayed five rows with one positive outlier. The reports became clearer but the trading system still had no robust edge evidence.

**Most dangerous failure:** We treated “strict FV gate ready” or “paper canary submitted_order_count=5” as permission to fund/live-submit, skipping the negative LCB and live-vs-shadow telemetry gaps.

**Hidden assumption:** More paper samples from the same narrow segment will improve the LCB rather than reveal that the current edge is not tradable after spread/adverse selection.

**Plan changes from premortem:**

- Task 1 must explicitly label the plan summary as advisory-only/not-runtime.
- Task 1 must name paper PnL/LCB as primary over cross-venue/broad-reprobe diagnostics when it is blocked.
- Subsequent slices must collect fresh candidate identities and report outlier/concentration risk, not reuse the same paper payloads.
- Funding/live boundaries remain separate even after a paper LCB pass.

**Pre-execution checklist:**

- [ ] No live submit/cancel/replace/signer paths touched.
- [ ] RED test observed before implementation.
- [ ] Snapshot output preserves all authorization/funding flags as false.
- [ ] Latest real artifacts show the new plan summary and the current primary blocker.
- [ ] Targeted tests and local gates pass before publishing.
