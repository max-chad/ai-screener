# Wave 6 runtime scoring promotion plan

> **For Hermes:** implement this on `bot/276792-wave6-runtime-promotion` with strict TDD and small logical commits.

## Goal

Close Wave 6 by wiring semantic-shadow evidence and offline forecast shadow evidence into runtime validation so monitor / reject / promote decisions become more conservative when shadow evidence is weak or risky, while all live submit gates remain deterministic and fail-closed.

## Why this is the next slice

`origin/main:docs/plans/2026-04-22-semantic-dspy-foundation-plan.md` now closes Wave 5 and explicitly hands off to Wave 6. The current repo state already emits semantic-shadow metadata and offline forecast evidence, but `src/agents/validation_agent.py` still scores rows from raw confidence only, and `src/agents/coordinator.py` / `src/run_cycle.py` do not yet let that shadow evidence influence runtime validation decisions.

## Current gap summary

Already present:
- semantic-shadow metadata is propagated into scan rows / hypotheses / journal entries,
- offline forecast evaluation and family scorecards are computed and exported in `run_cycle`,
- deterministic governance and live safety gates already sit after validation.

Missing for Wave 6:
- validation-time score penalties / monitor-only caps from semantic ambiguity / semantic risk,
- validation-time use of offline forecast family evidence,
- a deterministic `shadow evidence required before promotion` rule once forecast shadow history exists,
- decision-trace / artifact evidence showing when shadow evidence reduced scores or blocked promotion.

## Architecture

Keep the live path fail-closed by making Wave 6 **one-way conservative**:
- semantic / forecast shadow layers may **lower** validation scores or cap a candidate to monitor / reject,
- they may **never** boost a score above the existing baseline confidence,
- governance, allowlists, kill switch, execution caps, inventory checks, and live safety stay downstream and unchanged.

Implementation shape:
1. Compute forecast family shadow evidence before `Coordinator.run_cycle()`.
2. Annotate hypotheses with compact runtime shadow metadata derived from offline forecast scorecards.
3. Extend `ValidationAgent` to apply deterministic semantic + forecast penalties / promotion caps from metadata.
4. Extend `Coordinator` decision traces with enough overlay detail to audit why a row was capped or penalized.
5. Extend `run_cycle` artifacts with runtime shadow summary counts / reason rollups.

## Non-goals

- No DSPy or ML inference in the live-critical path.
- No score boosts from shadow evidence.
- No weakening of governance or live safety gates.
- No changes to executor-side submit / reconcile behavior.

## Files to modify

Primary:
- `src/agents/validation_agent.py`
- `src/agents/coordinator.py`
- `src/run_cycle.py`

Tests:
- `tests/agents/test_validation_agent.py`
- `tests/agents/test_coordinator_safety.py`
- `tests/test_run_cycle.py`

Docs:
- `docs/plans/2026-04-22-semantic-dspy-foundation-plan.md`

## Planned TDD slices

### Slice 1 — validation-agent semantic / forecast overlay behavior
Add failing tests for:
- semantic ambiguity block caps a promotable row to monitor,
- semantic ambiguity / semantic risk penalties lower the validation score,
- forecast shadow evidence missing or non-robust blocks promotion when runtime shadow evidence is required,
- strong forecast shadow evidence still allows promotion.

Then implement minimal validation-agent support for:
- semantic penalty calculation,
- forecast penalty calculation,
- promotion-block reasons,
- base-vs-adjusted validation score accounting.

### Slice 2 — coordinator traceability for Wave 6 overlays
Add failing tests for:
- decision traces capture base score, semantic penalty, forecast penalty, and shadow block reasons,
- live path still stays blocked unless downstream governance / live safety allow it,
- monitor-only caps from Wave 6 do not bypass existing fail-closed behavior.

Then extend coordinator trace objects / plumbing accordingly.

### Slice 3 — run_cycle runtime shadow wiring and artifact proof
Add failing tests for:
- `run_single_cycle()` derives forecast family shadow metadata from offline scorecards before validation,
- runtime shadow evidence affects promoted vs monitored outcomes when historical shadow data exists,
- summary/artifact payload exposes runtime shadow reason counts and penalty counts,
- no-history runs remain backward-compatible enough to avoid false hard blocking when no forecast shadow history exists yet.

Then implement:
- pre-validation forecast scorecard computation from prior journal history,
- per-family runtime shadow metadata injection into hypotheses,
- artifact summary counters / reason maps for Wave 6.

### Slice 4 — wave closeout docs
Update the canonical roadmap with a Wave 6 closeout checkpoint that cites:
- validation-agent tests,
- coordinator safety tests,
- run_cycle artifact tests,
- preserved fail-closed guardrails.

## Validation

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

Targeted RED/GREEN loops:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/agents/test_validation_agent.py`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/agents/test_coordinator_safety.py`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/test_run_cycle.py`

## Blocker criteria

Stop and report if any of these turns out true:
- Wave 6 requires expanding live-submit permissions rather than only lowering scores / capping decisions,
- the existing scorecard artifacts are too weak to derive deterministic per-family runtime shadow evidence,
- satisfying Wave 6 would require schema / persistence changes broad enough to endanger live safety without a separate migration slice.
