# Structural subset/superset relation slice

> For Hermes: continue on `bot/276792-subset-superset-relations` and implement this with TDD in small commits.

## Goal
Add deterministic structural `subset` / `superset` relation typing on top of the existing semantic-foundation relation taxonomy, without changing live-submit behavior.

## Why this slice next
The merged semantic-foundation plan now says Wave 5 offline diagnostics are complete, and the remaining named open design gap is that `subset` / `superset` have not been completed as deterministic relation types.

## Local research / preflight findings
- Current relation taxonomy lives in `src/strategies/structural_monitor.py`.
- Existing directional strictness helpers already exist:
  - `_compare_threshold_strictness(...)`
  - `_compare_comparator_strictness(...)`
  - `_compare_timeframe_strictness(...)`
- Current relation collection is symmetric: `_classify_relation_pair(...)` returns the same type tuple for both markets.
- Existing tests already cover strict-vs-loose pricing semantics through `threshold_ladder`, `comparator_split`, and `timeframe_ladder`, so subset/superset can be derived conservatively from those same helpers.
- No external API/docs research is needed for this slice; behavior is repo-local design.

## Guardrails
- No live-submit path changes.
- No execution-mode changes.
- No new fail-open behavior.
- Structural opportunity scoring may reuse existing strict-vs-loose logic for the `subset` side only; `superset` should stay advisory/monitor-only unless the code already proves a safe directional trade.

## Files likely to change
- Modify: `src/strategies/structural_monitor.py`
- Modify: `tests/strategies/test_structural_monitor.py`
- Possibly update: `docs/plans/2026-04-22-semantic-dspy-foundation-plan.md`

## Planned steps
1. Add failing tests for directional relation typing:
   - stricter threshold side gets `subset`
   - looser threshold side gets `superset`
   - same for comparator/timeframe strictness if covered compactly
2. Add failing tests for monitor rows:
   - `structural_subset_monitor:*` row is emitted
   - `structural_superset_monitor:*` row is emitted
   - subset row can reuse strict-vs-loose opportunity template safely
   - superset row remains advisory if no safe trade is implied
3. Refactor relation classification to support asymmetric per-market relation types.
4. Extend monitor-family mapping / signal bases for `subset` and `superset`.
5. Run targeted tests first, then full repo validation.
6. Commit code slice, then update the semantic-foundation plan checkpoint if behavior is now complete.

## Validation
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
