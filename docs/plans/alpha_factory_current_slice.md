# Alpha Factory Current Slice

Updated: 2026-05-13

## Active PR

- PR: https://github.com/max-chad/ai-screener/pull/24
- Branch: `bot/20260509-alpha-factory-data-coverage-foundation`
- Mode: advisory/reporting/validation only

## Completed latest slice

- Stage 5.1 — Strategy-family contracts
- Central-plan progress: 55.0%
- Last completed substage: `stage_5_1_strategy_family_contracts`
- Next substage: `stage_5_2_forecast_oos_calibration_repair`

## Current safety constraints

- `live_authorized=false`
- `canary_authorized=false`
- no live submit/cancel/replace
- no `/exchange` runtime enablement
- no signer/private-key paths
- green tests are not trading authorization

## Recent implementation notes

- `src/reporting/phase3_ev_governance_artifacts.py` validates strategy-family contracts for Phase 3 EV governance promotion-review readiness.
- Required contract fields are `family_id`, `signal_definition`, `data_requirements`, `entry_rule`, `exit_or_markout_rule`, `cost_model`, `capacity_model`, `known_failure_modes`, `oos_test`, and `promotion_gate`.
- Contract rows can be supplied via `phase3_strategy_family_contract_rows`, `strategy_family_contract_rows`, or `phase3_strategy_family_contracts`.
- Missing/incomplete contracts block `candidate_ev_governance` with `missing_strategy_family_contract` / `incomplete_strategy_family_contract`.
- Non-advisory or runtime-scoped contracts block with `strategy_family_contract_not_advisory_only` / `strategy_family_contract_not_for_runtime_policy`.
- Contract enforcement only gates allowlist/promotion-review candidates; positive-watch families outside promotion review are not newly blocked.
- `src/reporting/monetization_report.py` forwards per-cycle strategy contract rows into Phase 3 EV governance summaries and includes contract gap/default fields in empty summaries.
- `src/reporting/alpha_factory_status.py` now marks Stage 5.1 complete and points the next iteration to forecast/OOS calibration repair.

## Verification for latest slice

- RED targeted tests first failed on missing `strategy_family_contract_complete` / missing contract blockers.
- Targeted contract tests: `pytest -q tests/reporting/test_phase3_ev_governance_artifacts.py` — 38 passed.
- Related targeted verification: `pytest -q tests/reporting/test_phase3_ev_governance_artifacts.py tests/reporting/test_monetization_report.py tests/reporting/test_alpha_factory_status.py` — 124 passed.
- Full gates: `./scripts/lint.sh && ./scripts/test.sh && ./scripts/build.sh && ./scripts/audit_gates.sh` — passed; `1136 passed`; secret scan `0 findings`, `secret_scan_passed=true`.
- Bounded diff-only review: PASS; no runtime/live authorization paths found.

## Next best slice

Stage 5.2 — Forecast/OOS calibration repair.

Target acceptance:

- market-baseline calibration shadow experiment runs offline;
- capped hybrid/probability-delta trials are evaluated OOS;
- Brier/log-loss/after-cost net PnL/support evidence is explicit;
- no threshold/gate relaxation until evidence beats baseline;
- remains advisory-only and not canary/live authorization.
