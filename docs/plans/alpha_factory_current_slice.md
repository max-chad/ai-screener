# Alpha Factory Current Slice

Updated: 2026-05-13

## Active PR

- PR: https://github.com/max-chad/ai-screener/pull/24
- Branch: `bot/20260509-alpha-factory-data-coverage-foundation`
- Mode: advisory-only evidence/reporting; no live/canary authorization.

## Current stage

- Completed slice: Stage 6.2 — Canary manifest and controls.
- Next slice: Stage 6.3 — Separate canary PR.
- Central-plan progress: 76.0%.

## Stage 6.2 implementation

- Added `stage_6_2_canary_manifest_and_controls` to `alpha_factory_status`.
- Package remains advisory-only, not-for-runtime-policy, and requires a separate PR before any canary/live enablement.
- Separate-PR readiness requires:
  - Stage 6.1 readiness audit package green
  - explicit user approval artifact reference
  - tiny `max_notional_per_order <= 5.0`
  - `max_orders_per_cycle == 1`
  - max daily loss cap `<= 10.0`
  - family/category/market allowlist for the selected candidate
  - kill switch tested
  - durable pre-submit intent ledger
  - duplicate retry submission guard
  - mandatory reconciliation
  - unknown order state blocks submit
- Missing approval or duplicate retry guard fails closed into explicit blockers.
- Status advances to Stage 6.3, but this PR still does not authorize canary/live.

## Safety boundaries

- No live submit/cancel/replace.
- No `/exchange` runtime enablement.
- No signer/private-key paths.
- No canary authorization.
- Stage 6.3 must be a separate PR before any live/canary enablement can be considered.

## Verification

- Targeted status/observe: `16 passed`.
- Related reporting targeted: `121 passed`.
- Full gates: `./scripts/lint.sh && ./scripts/test.sh && ./scripts/build.sh && ./scripts/audit_gates.sh` — 1150 passed; secret scan 0 findings / `secret_scan_passed=true`.
- Bounded diff-only review: PASS after fixing exact family/category/market allowlist coverage; no live/canary authorization leakage found.
