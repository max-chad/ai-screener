# Single-Venue Economics/Governance Funnel Implementation Plan

> **For Hermes:** Implement with strict TDD, bounded diff-only review, and OpenClaw PR workflow.

**Goal:** Convert PR #25's aggregate same-venue advisory diagnostics into a candidate-level economics/governance funnel that can identify 1-3 paper-review candidates or explain the exact blocker preventing them.

**Architecture:** Keep the first implementation reporting-only inside `scripts/analyze_money_readiness_snapshot.py`. Add a new additive snapshot block that derives candidate-level/family-level completeness and blocker classifications from existing cycle-summary rollups before any fresh quote reprobe or fill replay work. No runtime, signer, paper execution, canary, or live policy path changes.

**Tech Stack:** Python, existing JSON artifact readers, pytest regression tests, local `./scripts/audit_gates.sh`, GitHub Actions matrix.

---

## Premortem

**Frame:** Six months from now this plan failed.

**Most likely failure:** We added another aggregate dashboard that says `regime_halt` and `missing_fee_model`, but still cannot answer which candidate/family is closest to paper review. The next team wastes cycles reprobbing everything and building replay around a `0/0` funnel.

**Most dangerous failure:** We treat `regime_halt` / `robustness_failed` as annoying gates to bypass rather than safety/evidence categories to classify. That would fabricate progress toward paper/live and recreate the self-deception PR #25 was designed to prevent.

**Hidden assumption:** At least one broader same-venue family has a real after-cost edge once economics, freshness, probability, and replay evidence are complete. This is not proven; the plan must make absence of such a family explicit.

**Plan changes from premortem:**
- Add candidate/family-level readiness rows, not only global counts.
- Keep all outputs `advisory_only`, `not_for_runtime_policy`, `paper_execution_authorized=false`, `live_authorized=false`.
- Classify blockers as evidence/governance/economics/freshness/replay instead of weakening gates.
- Gate fresh quote reprobe behind complete economics skeleton.
- Gate fill-qualified replay behind candidates plus fresh executable quotes.

**Pre-execution checklist:**
- [x] Confirm PR #25 is merged and branch is from updated `main`.
- [x] Add RED tests before analyzer implementation.
- [x] Verify no runtime/live/signer files are touched.
- [x] Run targeted pytest, full `./scripts/audit_gates.sh`, secret scan.
- [x] Run bounded diff-only review before publishing.

---

## Acceptance Gate

This PR/slice succeeds when the snapshot contains an additive `single_venue_economics_governance_funnel` block with:

- `advisory_only=true` and `not_for_runtime_policy=true`;
- explicit no-live/no-paper authorization flags;
- `candidate_counts` from current cycle;
- a `candidate_level_economics_completeness` table with required fields:
  - `fee_model`
  - `capacity`
  - `probability`
  - `adverse_selection_cost`
  - `quote_freshness`
  - `fill_replay_eligibility`
- `family_readiness_rows` for top same-venue families;
- blocker groups for governance, promotion, forecast/probability, economics, freshness, and replay;
- `fresh_quote_reprobe_eligible=false` unless at least one family/candidate has a complete economics skeleton;
- `fill_replay_eligible=false` unless fresh quote evidence is also ready;
- `paper_review_candidate_limit=3` and no execution authorization.

## Slice 1: Snapshot-level funnel foundation

**Objective:** Make the analyzer emit the economics/governance funnel from existing rollups.

**Files:**
- Modify: `scripts/analyze_money_readiness_snapshot.py`
- Test: `tests/scripts/test_analyze_money_readiness_snapshot.py`
- Docs: `docs/plans/2026-05-15-single-venue-economics-governance-funnel-plan.md`

**TDD steps:**
1. Add a RED test that writes a cycle artifact with same-venue candidate families, governance blockers, promotion blockers, forecast blockers, economics blockers, stale quote blockers, and zero fill replay.
2. Assert the new funnel block exists and remains advisory/fail-closed.
3. Assert completeness rows classify missing economics fields and do not set reprobe/replay eligibility.
4. Implement the minimal helper in analyzer.
5. Run targeted pytest.
6. Run full gates.
7. Bounded diff-only review.
8. Commit/push/open PR.

## Slice 1 status

Implemented in this PR branch as the first safe slice:

- Added additive snapshot block `single_venue_economics_governance_funnel`.
- It remains advisory/fail-closed: no runtime policy, paper execution, or live authorization.
- Current live artifact read after implementation: proposed/rejected/promoted `942 / 899 / 0`; fresh quote reprobe remains ineligible; paper review remains not ready; next action is `classify_governance_and_economics_blockers_before_reprobe`.
- Targeted validation: analyzer tests pass (`9 passed`).
- Full validation: `./scripts/audit_gates.sh` pass (`1279 passed`, secret scan `0`).
- Independent review: PASS after fixing fail-closed safety/freshness and full-blocker-count findings.

## Slice 2 status

Implemented in this PR branch as the second safe slice:

- Added candidate-identity detection from `cycle.candidate_evidence`.
- Added top-3 `candidate_readiness_rows` with stable candidate key, family, market/token/side, primary blocker, economics skeleton completeness, quote freshness, fill replay eligibility, validation score, EV, and capacity.
- Current live artifact read after implementation: candidate identity is available with `1472` rows; top rows are still blocked by governance/economics/freshness, so paper review remains not ready.
- Targeted validation: analyzer tests pass (`10 passed`).

## Slice 3 status

Implemented in this PR branch as the third safe slice:

- Added `fresh_quote_reprobe_gate` to separate candidates that only need fresh quote evidence from candidates still blocked by governance/promotion/economics.
- Added per-row `fresh_quote_reprobe_candidate` and freshness-first primary blocker (`freshness:quote_freshness_not_ready`) for candidates with complete economics but stale/missing quote evidence.
- Kept reprobe advisory-only: it does not set fill replay, paper review, paper execution, or live authorization.
- Current live artifact read after implementation: candidate identity is available with `1039` rows, but `fresh_quote_reprobe_gate.candidate_count=0`; all current candidates are still blocked before reprobe, mainly by `promotion_blocked` / `forecast_global_shadow_not_accepted`.
- Targeted validation: analyzer tests pass (`12 passed`).

## Slice 4 status

Implemented in this PR branch as the final planned safe slice:

- Added `fill_replay_gate` so candidates with complete economics and fresh quotes are explicitly blocked by `replay:fill_qualified_replay_missing` until fill-qualified replay evidence exists.
- Added `paper_review_shortlist` with max 3 ranked paper-review candidates, strict candidate-key identity, and explicit `paper_execution_authorized=false` / `live_execution_authorized=false`.
- Fresh quote reprobe no longer stays eligible once quote freshness is already ready; the funnel advances to fill replay or paper-only shortlist review.
- Regression coverage includes missing/malformed candidate identity, missing fill replay, and a positive shortlist case.
- Targeted validation: analyzer tests pass (`15 passed`).

## Deferred slices

No implementation slices remain for this plan. Future work moves from reporting-only funnel completion to upstream evidence generation: actual fresh quote probes and fill-qualified replay production for live observe artifacts.
