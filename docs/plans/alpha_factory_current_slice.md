# Alpha Factory Current Slice

Updated: 2026-05-14

## Active PR

- PR: https://github.com/max-chad/ai-screener/pull/24
- Branch: `bot/20260509-alpha-factory-data-coverage-foundation`
- Mode: advisory-only evidence/reporting; no live/canary/scale-up authorization.

## Current stage

- Completed slice: Stage 7.1 — Scale-up review evidence package.
- Next slice: Stage 7.2 — User scale-up approval artifact.
- Central-plan progress: 85.0%.

## Stage 7.1 implementation

- Added `stage_7_1_scale_up_review_evidence_package` to `alpha_factory_status`.
- Package remains advisory-only, not-for-runtime-policy, and never authorizes scale-up/live/canary execution.
- The artifact can become `ready_for_user_scale_up_approval` only when all evidence-review gates are explicit and green:
  - Stage 6.4 tiny-canary postmortem is ready for scale-up review;
  - scale-up review packet ref is present;
  - postmortem review ref is present;
  - independent scale-up review ref is present;
  - full gates are green for the evidence package;
  - scale-up risk-limits ref is present;
  - rollback runbook ref is present;
  - no live/canary authorization leaked into the evidence PR;
  - no scale-up authorization leaked into the evidence PR.
- Missing packet/review/runbook/risk-limit evidence, red gates, or any authorization leak fail closed into explicit blockers.

## Safety boundaries

- No live submit/cancel/replace.
- No `/exchange` runtime enablement.
- No signer/private-key paths.
- No canary authorization.
- No scale-up authorization.
- This PR can report readiness for user scale-up approval review only; it cannot authorize merge/deploy/live/scale-up execution.

## Verification

- Targeted status: `16 passed`.
- Related reporting targeted: `121 passed`.
- Full gates: `./scripts/lint.sh && ./scripts/test.sh && ./scripts/build.sh && ./scripts/audit_gates.sh` — 1158 passed; secret scan 0 findings / `secret_scan_passed=true`.
- Bounded diff-only review: PASS; added follow-up regression for live/canary authorization leakage suggested by review.
