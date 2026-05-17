# Alpha Factory Current Slice

Updated: 2026-05-17

> Historical status file. This is not the active slice. Current monetization/trading-readiness work is tracked in PR #32 and audited in `2026-05-17-plan-implementation-audit.md`.

## Historical PR

- PR: https://github.com/max-chad/ai-screener/pull/25
- Branch: `bot/20260514-forecast-dataset-zero-row-root-cause`
- Mode: advisory-only evidence/reporting; no live/canary/scale-up authorization.

## Current stage

- Active slice: larger evidence/exactness slice — Phase 1 strict JSONL/readers/writers through strict numeric config parsing (Task 1.1–1.8), Phase 2 exact-equivalence repair (Task 2.1–2.5), Phase 3 probability diagnostics/guardrails (Task 3.1–3.3), and Phase 4 fee/cost provenance + EV attribution (Task 4.1–4.3).
- New source extract: `docs/reviews/2026-05-14-summary-external-review-extract.md` preserves uploaded `Summary.docx` theses.
- New merged roadmap: `docs/plans/2026-05-14-merged-external-review-monetization-roadmap.md` combines the current monetization evidence-chain plan with verified external-review findings.
- Existing planning artifact: `docs/plans/2026-05-14-monetization-evidence-chain-repair-plan.md` remains the original scoped evidence-chain plan.
- Key merge result: external review is credible but partly stale; JSONL strictness, paper validation parity, future timestamp blocking, duplicate-token residuals, and runtime/canary safety blockers were promoted into the merged roadmap while live/canary implementation stays separate.
- Current implementation progress: 19/43 roadmap implementation tasks complete (`44.2%`) — Task 1.1 through Task 1.8, Task 2.1 through Task 2.5, Task 3.1 through Task 3.3, and Task 4.1 through Task 4.3 are implemented in this slice.
- Current runtime-tuning progress: Slice A completed from the post-clean-start blockers; cross-venue outcome arbitrage now emits conservative prefilter counts and specific non-exact reason counts so exact-equivalence zeros distinguish known coarse mismatches from missing-field diagnostics. Added `scripts/analyze_money_readiness_snapshot.py` for compact fresh-artifact blocker snapshots. Slice B completed probability-provenance hardening: Hyperliquid probability inputs can now be per-underlying maps with explicit source provenance, missing map entries fail closed, cycle clock defaults to explicit `cycle_started_at`, and run-cycle/snapshot summaries surface `probability_provenance_ready_count`, input source counts, and `runtime_policy_probability_bridge_enabled=false`. Slice C completed fee/cost-provenance hardening: cross-venue fee settings can be explicitly supplied from env, market-fee provenance requires a non-generic source plus verified timestamp, malformed fee source/timestamp fails closed in both outcome and EV artifacts, and money-readiness snapshots surface fee-provenance blockers. Slice D completed freshness/fill-replay diagnostics: collector-only timestamps no longer count as executable quote freshness, `missing_executable_quote_timestamp` fails quote freshness readiness without dropping bundles, shadow execution replay surfaces quote freshness blocker rollups, and money-readiness snapshots show fill-replay freshness blockers. Slice E completed observe-tuning decision review: money-readiness snapshots now fail closed until exact equivalence, trusted probability provenance, verified fees, quote freshness, fill-qualified replay rows, and positive after-cost EV are all present; readiness only authorizes advisory threshold review and never live execution. Slice F started edge-unblocking instrumentation: money-readiness snapshots now expose an advisory `edge_funnel`, overcaution counterfactual candidates, and non-exact reason samples so parser/provenance false negatives can be separated from real economic blockers without weakening gates.
- Completed prior slice: Stage 7.4 — Scale-up execution remains blocked pending separate PR merge and deploy approval.
- Prior central-plan progress: 100.0%.

## PR #25 closeout

Status: closed for implementation on this plan; PR is ready for human review/merge, not merged by the agent.

Closeout snapshot:
- Latest HEAD: `9049eb7 audit same venue candidate blockers`.
- GitHub PR state: open, not draft, `mergeable=MERGEABLE`, `mergeStateStatus=CLEAN`.
- Local full gate: `./scripts/audit_gates.sh` passed with `1276 passed`; lint/build passed; secret scan found `0` findings.
- Remote CI for latest head passed on Python 3.11, 3.12, 3.13, and 3.14.
- Final money-readiness state remains advisory/fail-closed: `live_authorized=false`, `paper_execution_authorized=false`, `runtime_policy_changed=false`.

Final monetization read:
- PM complement parity is exhausted in the fresh sample (`zero_executable_parity_gap` across scanned rows), so threshold tuning is not the next monetization lever.
- Broader same-venue advisory discovery is active but not paper-ready: candidates are proposed, then blocked by regime/robustness, forecast-shadow acceptance, and missing economics/freshness evidence.
- Next work should start in a new PR focused on governance/economics evidence for broader same-venue candidates before attempting paper replay.

Next-PR backlog:
1. Audit `regime_halt` / `robustness_failed` for same-venue advisory families and separate real safety halts from overly broad global gates.
2. Add candidate-level economics completeness diagnostics for fee, capacity, probability, adverse-selection cost, and quote freshness.
3. Run fresh quote reprobe only after at least one candidate has complete economics evidence.
4. Add fill-qualified replay only after candidates plus fresh quotes exist; do not build replay around current `0/0` state.

## Forecast dataset zero-row/root-cause hardening

- Fixed forecast labels so same-cycle repeated journal rows can never masquerade as future horizon labels.
- Added post-cycle forecast dataset diagnostics to cycle artifacts:
  - `forecast_dataset_after_cycle_rows`;
  - `forecast_dataset_after_cycle_input_summary`;
  - after-cycle family/horizon/label-source counts;
  - explicit `post_cycle_diagnostics_not_for_runtime_policy` phase marker.
- `observe_analytics` now distinguishes true no-scorecard cases from first-cycle label lag via `awaiting_future_cycle_labels` when journal rows exist but future labels do not yet.
- Current production corpus analysis after the reset showed that the old artifact had pre-cycle `journal_entry_count=0`, while storage already had journal rows; after applying the strict future-cycle rule, available historical labels are derived only from cross-cycle evidence, not same-cycle ordering artifacts.

## Stage 7.4 implementation

- Added `stage_7_4_scale_up_execution_blocked_pending_separate_pr` to `alpha_factory_status`.
- The execution-block package remains advisory-only, not-for-runtime-policy, and never authorizes deploy/live/canary/scale-up execution.
- `execution_blocked` remains `true` even when all deploy-review prerequisites are present.
- It can become `ready_for_deploy_review` only when all gates are explicit and green:
  - Stage 7.3 separate scale-up PR boundary is ready for user merge review;
  - scale-up execution artifact has a non-empty separate PR URL matching the Stage 7.3 boundary PR URL;
  - separate scale-up PR is merged;
  - deploy approval artifact is present;
  - deploy approval scope is review-only;
  - production/full gates are green;
  - runtime kill switch defaults on;
  - paper/dry-run defaults remain active;
  - live submit cap is zero until deploy;
  - no `/exchange` enablement leaked into the evidence PR;
  - no runtime secret access is present;
  - no deploy/live/canary/scale-up authorization leaked into the block artifact.
- Missing/mismatched PR URL, missing PR merge, missing deploy approval, red gates, unsafe runtime defaults, `/exchange` leakage, secret access, or authorization leakage fail closed into explicit blockers.

### Slice F.4 progress — recent Polymarket crypto up/down discovery

Status: completed in this slice.

Findings:
- Gamma's default active-event ordering can leave current crypto up/down events far outside the small token-efficient discovery budget, even though `order=startDate&ascending=false` surfaces them immediately.
- Blindly promoting all recent events would burn the probe budget on unrelated markets; the recent-event path is therefore filtered to crypto up/down rows and remains advisory-only.
- Fresh observe probe after this slice collected current Polymarket crypto up/down rows, but exact cross-venue pairs are still zero because the available Hyperliquid public outcome was a BTC 1d priceBinary while current Polymarket rows are short-window Chainlink up/down contracts with mismatched expiry/target provenance. This is a real monetization blocker, not a parser failure.

Changes:
- Added `PolymarketClient.get_recent_events()` using active, open Gamma events ordered by `startDate` descending.
- Added focused recent-event discovery before generic Gamma pages for ingest paths, filtered to crypto up/down markets.
- Prioritized crypto up/down markets in cheap/batch probe ranking without changing exactness or runtime/live execution gates.
- Added regressions proving current crypto up/down rows are probed first while generic recent events do not consume the focused path.

Safety:
- No signer/live-submit/cancel/replace/deploy/runtime policy path touched.
- Exactness remains fail-closed; the fresh probe still reports `exact_cross_venue_pairs=0` and `live_submit_attempts_in_cycle=0`.

### Slice F.5 progress — single-venue inefficiency track visibility

Status: completed in this slice.

Premortem frame: if monetization stalls six months from now, the likely reason is over-focusing on exact cross-venue pairs while ignoring easier same-venue inefficiency evidence already produced by Polymarket CLOB parity and Hyperliquid parity diagnostics.

Findings:
- Single-venue inefficiencies should be a first-class research track before forcing cross-platform exact equivalence. They have lower semantic-matching burden and can generate paper candidates sooner.
- Cross-venue remains valuable for locked arbitrage, but it should not block measurement of Polymarket-internal outcome parity or Hyperliquid same-contract parity edges.

Changes:
- `scripts/analyze_money_readiness_snapshot.py` now surfaces a `single_venue_inefficiency` block with Polymarket `outcome_parity_mispricing` rows and Hyperliquid parity artifact counts.
- The advisory `edge_funnel` now includes `single_venue_candidate_rows`, `polymarket_outcome_parity_rows`, and `hyperliquid_parity_opportunity_rows` before the cross-venue exactness gates.
- Added regression coverage so same-venue counts stay advisory-only/not-for-runtime-policy and cannot imply live authorization.
- Added `single_venue_paper_review` as a separate advisory gate with explicit blockers (`no_single_venue_candidates`, HL parity blockers, quote freshness, fill replay) and next actions before any paper-funnel review.
- Added Hyperliquid parity edge/capacity rollups (`opportunity_type_counts`, max after-cost edge bps, opportunity capacity, blocked capacity) and propagated them into cycle summaries and `single_venue_evidence_quality` for faster triage of same-venue monetization blockers.
- Added an advisory Polymarket outcome parity artifact (`polymarket-outcome-parity-cycle-*.json`) with underround/overround counts, max gap bps, book-depth capacity rollups, and source-type counts; the artifact is generated from scan rows only and does not generate execution signals.
- Added Polymarket parity evidence-quality diagnostics (`evidence_quality_ready`, ready/blocked row counts, and issue counts for missing market/token/outcome/source/depth) and surfaced `polymarket_outcome_parity_evidence_incomplete` as a fail-closed single-venue paper-review blocker.
- Added Polymarket outcome parity scan/no-edge diagnostics in scanner/cycle/snapshot (`polymarket_outcome_parity_scanned_*`, no-edge counts, max scan gap bps, scan depth/source counts), plus a fail-closed paper-review blocker/action for scanned rows with no executable edge (`polymarket_outcome_parity_scan_no_edge` -> `expand_or_recalibrate_polymarket_parity_discovery`).
- Added PM parity no-edge reason counts (`zero_executable_parity_gap`, `below_min_edge_threshold`, missing bid/ask book levels, zero depth) to make the current high-scan/no-candidate state actionable before changing thresholds or execution policy.
- Added snapshot fallback reason classification for legacy/current cycle artifacts that already have PM no-edge rows but no explicit reason counts (`legacy_zero_executable_parity_gap` / `legacy_no_edge_reason_unavailable`), so existing artifacts remain actionable without rerunning collection.
- Added single-venue paper-review blocker details for no candidates, PM scan/no-edge, PM evidence quality, HL blockers, quote freshness, fill replay, and unexpected live activity; this keeps blocker strings stable while making the next action diagnosable from one snapshot.
- Added `profit_blocker_research` to classify readiness blockers by reality/scope: real single-venue blockers, downstream evidence gaps, and cross-venue blockers that are real for locked arb but should not be primary blockers for the single-venue-first track.
- Added `same_venue_candidate_audit` to move beyond PM complement parity: summarize broader same-venue advisory candidate supply, family mix, governance blockers, forecast gaps, EV/economics blockers, and the next paper-funnel prerequisite.
- Added `fresh_cycle_analysis` to summarize latest cycle discovery coverage, candidate governance, single-venue no-edge evidence, paper/cross-venue blockers, and ordered monetization next actions.
- `single_venue_inefficiency` / `single_venue_evidence_quality` now prefer the Polymarket parity artifact rollups over raw scan-family counts when available, while preserving scan-count fallback for older artifacts.

Safety:
- Reporting/snapshot only; no signer/live-submit/cancel/replace/deploy/runtime policy path touched.
- Single-venue counts explicitly keep `runtime_policy_changed=false` and `cross_venue_still_required_for_locked_arbitrage=true`.

## Safety boundaries

- No live submit/cancel/replace.
- No `/exchange` runtime enablement.
- No signer/private-key paths.
- No canary authorization.
- No scale-up authorization.
- No deploy authorization.
- This PR can report deploy-review readiness for a later separate scale-up PR only; it cannot authorize deploy/live/scale-up execution.

## Verification

- RED targeted status for Stage 7.4: `3 failed` before implementation (`KeyError: stage_7_4_scale_up_execution_blocked_pending_separate_pr`).
- Review-regression RED: missing/mismatched execution PR URL could pass deploy review; added regression before fix.
- Targeted status after implementation/fix: `24 passed`.
- Full gates: `./scripts/lint.sh && ./scripts/test.sh && ./scripts/build.sh && ./scripts/audit_gates.sh` — 1166 passed; secret scan 0 findings / `secret_scan_passed=true`.

## Review status

- First bounded review found a blocking false-positive: Stage 7.4 readiness did not require a non-empty execution PR URL matching the Stage 7.3 boundary PR URL.
- Fixed with explicit URL-present and URL-match gates plus regression coverage.
- Narrow second-pass review: PASS; no blocking issues.

### Slice F.2 progress — observe-only Hyperliquid evidence plumbing

Status: completed.

Findings:
- The production observe-only wrapper was preserving safety overrides but did not include Hyperliquid public-observe env knobs in its effective env/reporting layer.
- Manual advisory probe with Hyperliquid enabled produced probability rows (`available_count=2`, provenance ready), but exactness remained zero because current Polymarket observed universe still has only generic binary outcomes versus one Hyperliquid BTC price binary.

Changes:
- Default observe-only service now enables public Hyperliquid observe evidence while keeping probability modeling disabled unless explicit observe-prefixed inputs are provided.
- Added observe-prefixed passthrough for probability spot/vol inputs and their provenance sources.
- Added tests for default public Hyperliquid observe enablement and explicit probability override plumbing.

Safety:
- No signer/live-submit/cancel/replace/deploy path touched.
- Existing hard overrides remain: live disabled, kill switch true, dry-run true, executor force-block true, allowlists empty.

Next blocker after fresh data probe (cycle `1778794990`):
- `cross_venue_candidate_pairs=2704`; `cross_venue_pairs_after_prefilter=44`; `exact_cross_venue_pairs=0`; `probability_available_rows=2`; `probability_provenance_ready_rows=2`.
- Prefilter blocker: `prefilter_expiry_mismatch=2660`.
- Post-prefilter exactness blockers: `missing_underlying=44`, `missing_target_price=44`, `missing_expiry=44`, `missing_settlement_source=44`, `side_polarity_mismatch=22`.
- This confirms Hyperliquid/probability evidence is no longer the structural zero; the next blocker is Polymarket event identity extraction/discovery for near-expiry candidate pairs.

### Slice F.3 progress — Polymarket title/event identity extraction

Status: completed in commit `cf0ee78`.

Findings:
- Gamma market/event payloads can carry contract identity in `title` / event title even when `question` is generic, but the normalized client only preserved `question` and `event_title` while the adapter only inspected `question`/`title`/`slug`.
- Parser widening can create false crypto identities if title/event fields are concatenated; the slice keeps extraction source-local and priority ordered.

Changes:
- `PolymarketClient.parse_market` now preserves market `title` with event-title fallback.
- Polymarket outcome adapter now extracts price-binary identity from `question`, `title`, `event_title`, `slug`, or `event_slug` one field at a time.
- Added support for `above or below $X` title wording.
- Added regressions for generic-question title/event-title extraction and mixed title/event-title assets so BTC/ETH identities cannot be minted from different fields.

Safety:
- Advisory parser/evidence only; no signer/live-submit/cancel/replace/deploy/runtime policy path touched.
- Exactness gates remain fail-closed on settlement source, expiry, side polarity, target, rules evidence, and executable book evidence.

### Slice F.1 progress — Polymarket crypto contract identity

Status: in progress on PR #25.

Observed issue: the current active observe snapshot is dominated by arbitrary Polymarket political rows paired against Hyperliquid crypto outcomes because unknown Polymarket contract terms are allowed through the advisory prefilter for diagnostics. That is correct fail-closed behavior, but it creates structural zeroes for monetization until real crypto contract identity is extracted and separately classified.

Implemented direction:
- preserve terminal price binaries as `priceBinary` only for close/settle/end/be-above-or-below style questions;
- classify path-dependent crypto hit/reach/dip markets as `barrierBinary`, not `priceBinary`, so they can be modeled later without becoming false exact cross-venue pairs;
- parse compact threshold suffixes such as `$150k`, `$1m`, and decimal thresholds;
- keep ATH/fees/ETF/AUM/volume-style markets unfilled because those are not spot-price contracts.

Live Gamma reconnaissance over the first 10,100 active markets found 216 crypto-related markets; local parser replay after this slice classified 104 as `barrierBinary` and left 112 as `binary_outcome`. This is not profitability proof, but it removes a real structural-zero source for a future barrier-pricing paper segment without weakening exactness gates.
