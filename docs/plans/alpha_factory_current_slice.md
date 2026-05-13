# Alpha Factory Current Slice

Updated: 2026-05-13

## Active PR

- PR: https://github.com/max-chad/ai-screener/pull/24
- Branch: `bot/20260509-alpha-factory-data-coverage-foundation`
- Mode: advisory-only evidence/reporting; no live/canary authorization.

## Current stage

- Completed slice: Stage 5.6 — Statistically useful observe window.
- Next slice: Stage 6.1 — Readiness audit package.
- Central-plan progress: 70.0%.

## Stage 5.6 implementation

- Added `stage_5_6_observe_window_readiness` to `alpha_factory_status`.
- Readiness remains advisory-only and not-for-runtime-policy.
- Stage 6 planning readiness requires:
  - `cycles >= 100`
  - `independent_days >= 3`
  - `distinct_markets_per_candidate_family >= 20` for ranked candidates
  - `ev_complete_candidates >= 100`
  - `fill_qualified_replay_rows >= 100`
  - positive category/source LCB for selected leaderboard rows
  - stale/future quote blockers near zero
  - missing economics blockers zero
  - artifact retention evidence present
- Added decision-summary support for independent days and family market coverage.
- Missing/incomplete evidence fails closed into explicit blockers.

## Safety boundaries

- No live submit/cancel/replace.
- No `/exchange` runtime enablement.
- No signer/private-key paths.
- No canary authorization.
- This PR remains evidence/reporting only.

## Verification

- Targeted status/observe: `13 passed`.
- Related reporting targeted: `118 passed`.
- Full gates: `./scripts/lint.sh && ./scripts/test.sh && ./scripts/build.sh && ./scripts/audit_gates.sh` — 1147 passed; secret scan 0 findings / `secret_scan_passed=true`.
- Bounded diff-only review: PASS after fixing review blockers around borrowed/global LCB, non-explicit replay fill evidence, artifact retention, and future-quote evidence.
