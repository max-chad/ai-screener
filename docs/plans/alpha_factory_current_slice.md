# Alpha Factory Current Slice

Updated: 2026-05-13

## Active PR

- PR: https://github.com/max-chad/ai-screener/pull/24
- Branch: `bot/20260509-alpha-factory-data-coverage-foundation`
- Mode: advisory/reporting/validation only

## Completed latest slice

- Stage 5.4 — Segment stability and anti-middle diagnostics
- Central-plan progress: 64.0%
- Last completed substage: `stage_5_4_segment_stability_and_anti_middle_diagnostics`
- Next substage: `stage_5_5_phase_3_candidate_leaderboard`

## Current safety constraints

- `live_authorized=false`
- `canary_authorized=false`
- no live submit/cancel/replace
- no `/exchange` runtime enablement
- no signer/private-key paths
- green tests are not trading authorization

## Recent implementation notes

- Stage 5.1: `src/reporting/phase3_ev_governance_artifacts.py` validates strategy-family contracts for Phase 3 EV governance promotion-review readiness.
- Stage 5.2: `src/reporting/observe_analytics.py` emits offline calibration repair shadow-trial evidence for market-baseline and capped hybrid-delta trials.
- Stage 5.3: `src/reporting/phase3_governance_artifacts.py` treats category/source provenance as an explicit advisory gate.
- Stage 5.4: `src/reporting/phase3_governance_artifacts.py` now surfaces family-level category entropy, per-category qualified rows, and per-category LCB evidence.
- A family cannot promote to allowlist review when its own active category LCB is <= 0, even if global/category rollups are positive.
- Broad positive families that hide non-positive or sparse category subsegments emit explicit `segment_stability_blockers` and remain watch-only.
- Category/source readiness remains fail-closed and keyed by `(market_category, market_category_source)`.
- All Stage 5.4 fields remain advisory-only / not-for-runtime.

## Verification for latest slice

- RED targeted tests first failed because globally positive families with non-positive/sparse category subsegments could still promote to allowlist review.
- Targeted Phase 3 governance/status tests: `pytest -q tests/reporting/test_phase3_governance_artifacts.py tests/reporting/test_alpha_factory_status.py` — 24 passed.
- Related targeted verification: `pytest -q tests/reporting/test_phase3_governance_artifacts.py tests/reporting/test_monetization_report.py tests/reporting/test_alpha_factory_status.py` — 107 passed.
- Lint: `./scripts/lint.sh` — passed.
- Full gates: `./scripts/lint.sh && ./scripts/test.sh && ./scripts/build.sh && ./scripts/audit_gates.sh` — 1144 passed; secret scan 0 findings / `secret_scan_passed=true`.
- Bounded diff-only review: PASS; no runtime/live authorization paths found and category/source provenance remained fail-closed.

## Next best slice

Stage 5.5 — Phase 3 candidate leaderboard.

Target acceptance:

- leaderboard ranks only advisory candidates that clear safety/evidence gates;
- ranking exposes why each family is review/watch/kill/suppressed;
- no runtime allowlist or canary/live authorization is produced;
- remains advisory-only and not canary/live authorization.
