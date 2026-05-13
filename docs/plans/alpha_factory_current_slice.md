# Alpha Factory Current Slice

Updated: 2026-05-13

## Active PR

- PR: https://github.com/max-chad/ai-screener/pull/24
- Branch: `bot/20260509-alpha-factory-data-coverage-foundation`
- Mode: advisory/reporting/validation only

## Completed latest slice

- Stage 5.3 — Category and source provenance
- Central-plan progress: 61.0%
- Last completed substage: `stage_5_3_category_and_source_provenance`
- Next substage: `stage_5_4_segment_stability_and_anti_middle_diagnostics`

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
- Stage 5.3: `src/reporting/phase3_governance_artifacts.py` now treats category/source provenance as an explicit advisory gate.
- Trusted category sources currently include `polymarket_tags`, `polymarket_api_metadata`, `venue_metadata`, and `manual_verified_metadata`.
- Title/heuristic/guess/inferred category sources are not trusted metadata and block category-level promotion even when category rollups otherwise match.
- Missing category source is explicit (`missing_category_source`) and blocks category-level promotion.
- Category/source mismatches remain fail-closed; readiness is keyed by `(market_category, market_category_source)` and cannot be borrowed across sources.
- All Stage 5.3 fields remain advisory-only / not-for-runtime.

## Verification for latest slice

- RED targeted tests first failed because title-heuristic and missing category source rows were still promoted to allowlist review.
- Targeted Phase 3 governance/status tests: `pytest -q tests/reporting/test_phase3_governance_artifacts.py tests/reporting/test_alpha_factory_status.py` — 22 passed.
- Related targeted verification: `pytest -q tests/reporting/test_phase3_governance_artifacts.py tests/reporting/test_monetization_report.py tests/reporting/test_alpha_factory_status.py` — 105 passed.
- Full gates: `./scripts/lint.sh && ./scripts/test.sh && ./scripts/build.sh && ./scripts/audit_gates.sh` — passed; `1142 passed`; secret scan `0 findings`, `secret_scan_passed=true`.
- Bounded diff-only review: PASS; missing/untrusted category source now blocks even without category readiness rollup, and no runtime/live authorization paths found.

## Next best slice

Stage 5.4 — Segment stability and anti-middle diagnostics.

Target acceptance:

- global positive averages cannot promote if category/source LCB is <= 0 or sparse;
- broad positives that hide unstable category subsegments emit explicit blockers;
- category entropy and per-category qualified rows/LCB are visible;
- remains advisory-only and not canary/live authorization.
