# Alpha Factory Current Slice

Updated: 2026-05-13

## Active PR

- PR: https://github.com/max-chad/ai-screener/pull/24
- Branch: `bot/20260509-alpha-factory-data-coverage-foundation`
- Mode: advisory/reporting/validation only

## Completed latest slice

- Stage 4.4 — Survival dashboard integration
- Central-plan progress: 52.0%
- Last completed substage: `stage_4_4_survival_dashboard_integration`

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
- `src/reporting/shadow_execution_replay_rollup.py` emits advisory survival labels, blocker rollups, and strict funnel counts/rates.
- Funnel dashboard stages are `raw_candidate_rows → observed_quote_or_replay_evidence → quote_checked → book_walk_fill_qualified → markout_observed → positive_markout_after_cost → closeout_resolved_after_markout → positive_closeout_after_markout`.
- Positive closeout without observed markout is counted as `closeout_without_markout_evidence` / `positive_closeout_without_markout_evidence`, not dashboard success.
- Monetization report passes survival funnel/blocker diagnostics under `execution_replay_oos_*` and renders them in markdown.
- Artifact row-count mismatch remains fail-closed in strict mode.

## Verification for latest slice

- RED targeted tests first failed on missing `survival_funnel_counts` / markdown dashboard output.
- Targeted iteration: `pytest -q tests/reporting/test_shadow_execution_replay_rollup.py::test_rollup_emits_survival_labels_by_family_category_and_source tests/reporting/test_shadow_execution_replay_rollup.py::test_rollup_survival_funnel_blocks_closeout_stage_skips tests/reporting/test_monetization_report.py::test_monetization_report_cli_loads_execution_replay_oos_summary tests/reporting/test_monetization_report.py::test_monetization_report_markdown_renders_execution_replay_survival_dashboard tests/reporting/test_monetization_report.py::test_monetization_report_survival_dashboard_blocks_stage_skips` — 5 passed
- Full related verification pending before publish.

## Next best slice

Stage 5.1 — Strategy-family contracts.

Target acceptance:

- every candidate family declares signal/data/entry/exit/cost/capacity/failure/OOS/promotion contract;
- no family emits promotion-review labels without a contract;
- contracts remain advisory-only and not canary/live authorization.
