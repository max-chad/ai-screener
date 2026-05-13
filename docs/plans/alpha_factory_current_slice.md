# Alpha Factory Current Slice

Updated: 2026-05-13

## Active PR

- PR: https://github.com/max-chad/ai-screener/pull/24
- Branch: `bot/20260509-alpha-factory-data-coverage-foundation`
- Mode: advisory/reporting/validation only

## Completed latest slice

- Stage 4.3 — Survival labels and rollups
- Central-plan progress: 49.0%
- Last completed substage: `stage_4_3_survival_labels_and_rollups`

## Current safety constraints

- `live_authorized=false`
- `canary_authorized=false`
- no live submit/cancel/replace
- no `/exchange` runtime enablement
- no signer/private-key paths
- green tests are not trading authorization

## Recent implementation notes

- `src/validation/shadow_execution_replay.py` loader requires strict markout/closeout evidence fields.
- All 7 markout horizons are preserved when observed: `5m`, `15m`, `30m`, `1h`, `2h`, `4h`, `24h`.
- Pending/stale/non-observed horizons must not appear in observed/net markout maps.
- Resolved closeout rows require finite non-bool `resolution_price`, `gross_resolution_pnl`, `net_resolution_pnl`, valid `win/loss`, and non-empty `outcome_source`.
- `src/reporting/shadow_execution_replay_rollup.py` emits advisory survival labels and blocker rollups by family/category/source.
- Monetization report passes through survival label/blocker diagnostics under `execution_replay_oos_*`.
- Artifact row-count mismatch remains fail-closed in strict mode.

## Verification for latest slice

- `pytest -q tests/reporting/test_shadow_execution_replay_rollup.py tests/reporting/test_monetization_report.py::test_monetization_report_cli_loads_execution_replay_oos_summary tests/reporting/test_monetization_report.py::test_monetization_report_adds_execution_replay_oos_empty_summary_when_missing_artifacts tests/reporting/test_alpha_factory_status.py` — 23 passed
- `pytest -q tests/reporting/test_shadow_execution_replay_rollup.py tests/reporting/test_monetization_report.py tests/reporting/test_alpha_factory_status.py` — 102 passed
- Full gates: `./scripts/lint.sh && ./scripts/test.sh && ./scripts/build.sh && ./scripts/audit_gates.sh` — 1130 passed; secret scan passed
- Independent review: PASS

## Next best slice

Stage 4.4 — Survival dashboard integration.

Target acceptance:

- dashboard shows raw → quote → book-walk → markout → closeout → OOS funnel;
- no stage can be skipped by positive raw EV alone;
- dashboard fields remain advisory-only and not runtime/canary authorization.
