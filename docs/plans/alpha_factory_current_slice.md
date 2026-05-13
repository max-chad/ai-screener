# Alpha Factory Current Slice

Updated: 2026-05-13

## Active PR

- PR: https://github.com/max-chad/ai-screener/pull/24
- Branch: `bot/20260509-alpha-factory-data-coverage-foundation`
- Mode: advisory/reporting/validation only

## Completed latest slice

- Stage 5.2 — Forecast/OOS calibration repair
- Central-plan progress: 58.0%
- Last completed substage: `stage_5_2_forecast_oos_calibration_repair`
- Next substage: `stage_5_3_category_and_source_provenance`

## Current safety constraints

- `live_authorized=false`
- `canary_authorized=false`
- no live submit/cancel/replace
- no `/exchange` runtime enablement
- no signer/private-key paths
- green tests are not trading authorization

## Recent implementation notes

- Stage 5.1: `src/reporting/phase3_ev_governance_artifacts.py` validates strategy-family contracts for Phase 3 EV governance promotion-review readiness.
- Required contract fields are `family_id`, `signal_definition`, `data_requirements`, `entry_rule`, `exit_or_markout_rule`, `cost_model`, `capacity_model`, `known_failure_modes`, `oos_test`, and `promotion_gate`.
- Contract rows can be supplied via `phase3_strategy_family_contract_rows`, `strategy_family_contract_rows`, or `phase3_strategy_family_contracts`.
- Missing/incomplete contracts block `candidate_ev_governance` with `missing_strategy_family_contract` / `incomplete_strategy_family_contract`.
- Non-advisory or runtime-scoped contracts block with `strategy_family_contract_not_advisory_only` / `strategy_family_contract_not_for_runtime_policy`.
- Contract enforcement only gates allowlist/promotion-review candidates; positive-watch families outside promotion review are not newly blocked.
- Stage 5.2: `src/reporting/observe_analytics.py` now emits offline calibration repair shadow-trial evidence for market-baseline and capped hybrid-delta trials.
- Shadow evidence now makes Brier, log-loss, after-cost net PnL proxy, support, recommended trial, readiness label, and blockers explicit.
- Threshold/gate relaxation remains fail-closed: `threshold_relaxation_authorized=false` unless a candidate beats market baseline on Brier, log-loss, and after-cost net PnL with sufficient support.
- All Stage 5.2 fields remain advisory-only / not-for-runtime.

## Verification for latest slice

- RED targeted test first failed on missing `calibration_bucket_weighted_offline_shadow_proxy` and missing explicit log-loss/PnL/threshold fields.
- Targeted observe/status tests: `pytest -q tests/reporting/test_observe_analytics.py tests/reporting/test_alpha_factory_status.py` — 11 passed.
- Related targeted verification: `pytest -q tests/reporting/test_observe_analytics.py tests/reporting/test_alpha_factory_status.py tests/reporting/test_monetization_report.py tests/reporting/test_phase3_ev_governance_artifacts.py` — 132 passed.
- Full gates: `./scripts/lint.sh && ./scripts/test.sh && ./scripts/build.sh && ./scripts/audit_gates.sh` — passed; `1139 passed`; secret scan `0 findings`, `secret_scan_passed=true`.
- Bounded diff-only review: PASS; missing cost evidence stays fail-closed and no runtime/live authorization paths found.

## Next best slice

Stage 5.3 — Category and source provenance.

Target acceptance:

- category/source is trusted metadata, not title guessing;
- category-source mismatches fail closed;
- unknown category is explicit and blocks category-level promotion;
- remains advisory-only and not canary/live authorization.
