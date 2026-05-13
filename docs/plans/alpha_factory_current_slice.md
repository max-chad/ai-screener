# Alpha Factory Current Slice

Updated: 2026-05-13

## Active PR

- PR: https://github.com/max-chad/ai-screener/pull/24
- Branch: `bot/20260509-alpha-factory-data-coverage-foundation`
- Mode: advisory/reporting/validation only; no runtime enablement.

## Current stage

- Completed through: Stage 5.5 — Phase 3 candidate leaderboard
- Active next: Stage 5.6 — Statistically useful observe window
- Progress: 67.0%

## Stage 5.5 scope

Add an advisory-only Phase 3 candidate leaderboard artifact that ranks only gate-clear governance rows and keeps watch/kill/suppressed blockers visible.

Acceptance:

- leaderboard remains advisory-only / not-for-runtime-policy;
- rows include family/category/source, count/economics/capacity/stale/missing-cost/OOS fields when present;
- only `advisory_allowlist_review` rows with no gate failures receive ranks;
- watch/kill/suppressed rows are included as excluded rows with explicit reasons;
- one huge positive trade cannot bypass upstream governance blockers.

## Files touched in current slice

- `src/reporting/phase3_governance_artifacts.py`
- `tests/reporting/test_phase3_governance_artifacts.py`
- `src/reporting/alpha_factory_status.py`
- `tests/reporting/test_alpha_factory_status.py`
- `docs/plans/alpha_factory_current_slice.md`

## Verification

- RED: `pytest -q tests/reporting/test_phase3_governance_artifacts.py::test_phase3_candidate_leaderboard_ranks_only_gate_clear_advisory_candidates` failed on missing `phase3_candidate_leaderboard_*` artifact.
- Targeted Phase 3/status: `pytest -q tests/reporting/test_phase3_governance_artifacts.py tests/reporting/test_alpha_factory_status.py` — 25 passed.
- Related targeted verification: `pytest -q tests/reporting/test_phase3_governance_artifacts.py tests/reporting/test_monetization_report.py tests/reporting/test_alpha_factory_status.py` — 108 passed.
- Full gates: `./scripts/lint.sh && ./scripts/test.sh && ./scripts/build.sh && ./scripts/audit_gates.sh` — 1145 passed; secret scan 0 findings / `secret_scan_passed=true`.
- Bounded diff-only review: PASS; no blocking findings on advisory-only leaderboard ranking, excluded-row handling, gate-clear logic, blocker visibility, or stage-status update.

## Safety notes

- No live submit/cancel/replace.
- No `/exchange` runtime enablement.
- No signer/private-key paths.
- No canary/live authorization.
- Outputs are advisory artifacts only.
