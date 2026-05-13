# Alpha Factory Current Slice

Updated: 2026-05-13

## Active PR

- PR: https://github.com/max-chad/ai-screener/pull/24
- Branch: `bot/20260509-alpha-factory-data-coverage-foundation`
- Mode: advisory/reporting/validation only

## Completed latest slice

- Stage 4.2 — Markout and closeout evidence
- Central-plan progress: 46.0%
- Last completed substage: `stage_4_2_markout_and_closeout_evidence`

## Current safety constraints

- `live_authorized=false`
- `canary_authorized=false`
- no live submit/cancel/replace
- no `/exchange` runtime enablement
- no signer/private-key paths
- green tests are not trading authorization

## Recent implementation notes

- `src/validation/shadow_execution_replay.py` loader now requires strict markout/closeout evidence fields.
- All 7 markout horizons are preserved when observed: `5m`, `15m`, `30m`, `1h`, `2h`, `4h`, `24h`.
- Pending/stale/non-observed horizons must not appear in observed/net markout maps.
- Resolved closeout rows require finite non-bool `resolution_price`, `gross_resolution_pnl`, `net_resolution_pnl`, valid `win/loss`, and non-empty `outcome_source`.
- Artifact row-count mismatch remains fail-closed in strict mode.

## Verification for latest slice

- `pytest -q tests/validation/test_shadow_execution_replay.py tests/reporting/test_alpha_factory_status.py tests/reporting/test_shadow_execution_replay_rollup.py` — 40 passed
- `pytest -q tests/reporting/test_monetization_report.py tests/test_run_cycle.py` — 211 passed
- Independent review: PASS

## Next best slice

Stage 4.3 — Survival labels and rollups.

Target acceptance:

- classify lifecycle labels: raw/quote/book-walk/markout/closeout/OOS candidates;
- emit counts by family/category/source;
- every candidate loss has a blocker explanation;
- labels remain advisory-only and not runtime/canary authorization.
