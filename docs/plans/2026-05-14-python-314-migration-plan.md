# Python 3.14 Migration Plan

## Objective

Move `ai-screener` toward the newest stable CPython line, currently **Python 3.14**, without breaking existing observe/paper-reporting behavior, losing artifacts, weakening CI, or changing live/canary semantics.

This is a compatibility hardening plan, not a runtime/deploy authorization. The project remains **advisory-only**: no live submit/cancel/replace, no signer/private-key handling, no `/exchange` enablement, no canary/deploy authorization, and no cap changes.

## Current baseline

- Package metadata: `requires-python = ">=3.11"`.
- CI baseline before this slice: Python 3.11 only.
- Operational safety posture: observe/paper-first; live/canary blocked by default.
- Compatibility target for this slice: keep Python 3.11 green while adding 3.12, 3.13, and 3.14 audit-gate coverage.

## Migration strategy

1. **Matrix first, runtime later.** Add CI coverage for Python 3.11, 3.12, 3.13, and 3.14 before changing deployment scripts or server interpreters.
2. **Keep Python 3.11 green.** Do not raise `requires-python` until all dependencies and operational hosts are proven on the newer runtime.
3. **No artifact mutation during interpreter migration.** Compatibility checks must not delete, rewrite, compact, or migrate existing observe artifacts; there is **no artifact deletion** in this plan.
4. **No schema rewrite.** Interpreter migration must not rewrite JSONL/cycle-report schemas, alter journal field semantics, or reinterpret historical evidence.
5. **Dependency compatibility gate.** If any dependency blocks Python 3.14 install or tests, pin/upgrade in a separate dependency slice with targeted evidence rather than silently skipping the matrix lane.
6. **Runtime rollout comes after CI.** Only after CI is green across the matrix should the server/runtime interpreter be changed, with explicit rollback to the previous interpreter and unchanged repo checkout.

## Acceptance gates

- CI runs the same `./scripts/audit_gates.sh` on `3.11`, `3.12`, `3.13`, and `3.14`.
- No matrix lane is marked `continue-on-error`.
- Local full audit gates pass before push.
- GitHub PR checks pass across all matrix lanes before any interpreter rollout is considered.
- `pyproject.toml` keeps `requires-python = ">=3.11"` until a later PR proves all operational hosts and dependencies support a narrower range.

## Rollout after this PR

1. Confirm PR CI matrix is green.
2. Inventory the active observe runner interpreter with `python --version`, service/timer unit environment, and any venv path.
3. Create a fresh Python 3.14 venv beside the old environment; do not mutate the old venv in place.
4. Install `.[dev]` and any operational extras into the new venv.
5. Run `./scripts/audit_gates.sh` under Python 3.14.
6. Run an observe/paper smoke that asserts `live_allowed=0`, `executions_submitted=0`, and `live_submit_attempts_in_cycle=0`.
7. Switch the runner to the new venv only after the smoke passes.
8. Rollback by pointing the runner back to the previous venv; do not rollback by deleting artifacts or rewriting state.

## Premortem

**Frame:** Six months from now the Python 3.14 migration failed.

**Most likely failure:** CI was updated optimistically but the production observe runner used a different venv/dependency set, so Python 3.14 passed in GitHub while scheduled collection failed at import/install time. The plan counters this by making runtime rollout a separate, explicit step after matrix CI and local venv smoke.

**Most dangerous failure:** The migration bundled interpreter upgrade with artifact cleanup or schema changes, making historical evidence incomparable or lost. The plan counters this with explicit **no artifact deletion** and **no schema rewrite** constraints, plus rollback by interpreter pointer only.

**Hidden assumption:** A newer Python version is automatically safer. It is only safer if every dependency, test, scheduled script, and evidence parser remains deterministic across versions.

**Plan changes from premortem:**

- Keep Python 3.11 in the matrix as the compatibility anchor.
- Treat Python 3.14 as an additional required lane, not an allowed failure.
- Defer operational interpreter switching until after CI and local venv smoke.
- Forbid data/artifact/schema mutations in the interpreter slice.

## Safety statement

This plan and the CI matrix do not touch live submit/cancel/replace behavior, signer/private-key paths, `/exchange`, runtime caps, or canary/deploy authorization. It is CI/runtime-compatibility governance only.
