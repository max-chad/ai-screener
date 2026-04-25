# Target adapter bounded submit/reconcile slice plan

> **For Hermes:** continue on `bot/276792-scan-volume-recovery-plan` / `PR #15`. This is the next bounded Phase A1 slice after the readiness-report checkpoint. Reduce `target_adapter_*_unsupported` blockers for submit/reconcile without pretending lifecycle readiness exists.

## Goal

Implement the first real target-adapter capability slice by giving `TargetPolymarketAdapter` bounded `submit` / `reconcile` implementations that use the SDK client path (`create_order` + `post_order` + `get_order`) instead of the legacy manual transport path, while keeping runtime fail-closed by default.

## Why this slice is next

The branch already has:
- adapter protocol/factory,
- executor routing through the adapter seam,
- isolated legacy transport,
- and a readiness report that clearly shows the remaining target blockers.

Right now the most obvious blockers are:
- `target_adapter_submit_unsupported`
- `target_adapter_reconcile_unsupported`

Those are the correct next blockers to shrink before touching cancel/heartbeat/order-manager substrate.

## Architecture

### Runtime rules
- `legacy` remains the default adapter.
- `target` keeps fail-closed runtime behavior by default.
- `TargetPolymarketAdapter` should advertise `submit=True` and `reconcile=True` only once it has real code paths behind them.
- Real target runtime should still require an explicit opt-in flag, so direct `adapter_kind="target"` usage does not silently hit the network in ad-hoc/test contexts.
- Even with that opt-in flag, real live submit remains blocked by the existing resting-order lifecycle guard unless lifecycle substrate is declared ready.

### Implementation shape
- add bounded SDK submit/reconcile builders that use:
  - `client.create_order(...)`
  - `client.post_order(...)`
  - `client.get_order(...)`
- wire `TargetPolymarketAdapter` to those builders
- default target adapter methods should fail closed with a clear pre-submit block reason such as `target_adapter_runtime_not_ready` unless explicit runtime opt-in is present
- keep `cancel`, `cancel_all`, and `heartbeat` unsupported
- update readiness probe so submit/reconcile are reported as supported, while cancel/heartbeat/lifecycle remain blockers

## Non-goals
- no cancel / cancel-all / heartbeat implementation yet
- no order-manager or websocket substrate yet
- no change to default `legacy` runtime path
- no relaxation of resting-order fail-closed behavior

## TDD plan

### RED
Add failing tests that prove:
1. target adapter capabilities now expose `submit=True` / `reconcile=True` but still fail closed by default with `target_adapter_runtime_not_ready`
2. target adapter can delegate submit/reconcile through injected target builders when explicit runtime opt-in is present
3. executor with `adapter_kind="target"` blocks with `target_adapter_runtime_not_ready` instead of `*_unsupported`
4. capability readiness report no longer lists target submit/reconcile as unsupported for the current repo, while cancel/cancel_all/heartbeat and lifecycle blockers remain

### GREEN
Implement the smallest bounded target path that satisfies those tests.

## Files
- Create: `docs/plans/2026-04-23-target-submit-reconcile-slice-plan.md`
- Modify: `src/live/polymarket_submitter.py`
- Modify: `src/live/polymarket_target_adapter.py`
- Modify: `src/live/polymarket_executor.py`
- Modify: `src/live/polymarket_capability_probe.py`
- Modify: `src/live/__init__.py`
- Modify: `src/run_cycle.py`
- Modify: `tests/live/test_polymarket_target_adapter.py`
- Modify: `tests/live/test_polymarket_executor.py`
- Modify: `tests/live/test_polymarket_capability_probe.py`
- Modify: `docs/plans/2026-04-23-clob-v2-compat-audit-plan.md`
- Modify: `docs/plans/2026-04-23-external-review-appendix-supplement-plan.md`
- Modify: `docs/runbooks/mvp-ops.md`

## Validation

Targeted:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_polymarket_target_adapter.py tests/live/test_polymarket_executor.py tests/live/test_polymarket_capability_probe.py`

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

## Blockers
- if target SDK submit/reconcile cannot be isolated without entangling legacy transport again
- if the runtime opt-in guard cannot prevent accidental target-path network calls in default/test contexts
- if readiness reporting would overstate operational readiness after submit/reconcile land
