# Target adapter bounded lifecycle-controls slice plan

> **For Hermes:** continue on `bot/276792-scan-volume-recovery-plan` / `PR #15`. This is the next bounded Phase A1 slice after target submit/reconcile. Reduce `target_adapter_cancel_unsupported`, `target_adapter_cancel_all_unsupported`, and `target_adapter_heartbeat_unsupported` without pretending the runtime has a real order-lifecycle substrate.

## Goal

Implement the next target-adapter capability increment by giving `TargetPolymarketAdapter` bounded `cancel`, `cancel_all`, and `heartbeat` implementations that use the SDK client path (`cancel(...)`, `cancel_all()`, `post_heartbeat(...)`) while keeping target runtime fail-closed by default and keeping operational readiness `false` until an order-manager substrate exists.

## Why this slice is next

The branch already has:
- adapter protocol/factory,
- isolated legacy transport,
- bounded target `submit` / `reconcile`,
- and a readiness report that now exposes the remaining lifecycle-control blockers explicitly.

At this checkpoint, the obvious remaining target-adapter blockers are:
- `target_adapter_cancel_unsupported`
- `target_adapter_cancel_all_unsupported`
- `target_adapter_heartbeat_unsupported`
- `order_manager_missing`
- `lifecycle_substrate_missing`

The correct next move is to shrink the first three without lying about the last two.

## Architecture

### Runtime rules
- `legacy` remains the default adapter.
- `target` remains fail-closed by default.
- `TargetPolymarketAdapter` may advertise `cancel=True`, `cancel_all=True`, and `heartbeat=True` only once real bounded implementations exist.
- Real target runtime must still require `enable_target_adapter_runtime=True`; ad-hoc `adapter_kind="target"` selection must not silently hit the network.
- `resting_order_mode_unsupported` remains the real live guard until order-manager / WS lifecycle substrate exists.

### Implementation shape
- extend the target submitter/client seam with builders for:
  - single cancel via `client.cancel(order_id)`
  - cancel-all via `client.cancel_all()`
  - heartbeat via `client.post_heartbeat(heartbeat_id)`
- wire `TargetPolymarketAdapter` to those builders
- keep legacy adapter capabilities unchanged
- update readiness probe so current repo no longer reports target cancel/cancel_all/heartbeat as unsupported, while it still reports:
  - legacy transport active
  - `order_manager_missing`
  - `lifecycle_substrate_missing`
  - `operationally_ready=false`

## Non-goals
- no order manager / open-order ledger yet
- no websocket market/user channels yet
- no automatic cancel/replace orchestration yet
- no default runtime switch away from `legacy`
- no relaxation of fail-closed resting-order behavior

## TDD plan

### RED
Add failing tests that prove:
1. target adapter capabilities now expose `cancel=True`, `cancel_all=True`, and `heartbeat=True`
2. target adapter still fails closed for those operations without explicit runtime opt-in
3. target adapter delegates cancel/cancel-all/heartbeat through injected builders when runtime opt-in is enabled
4. target submitter builders use SDK client methods instead of legacy transport
5. capability readiness report for the current repo no longer lists cancel/cancel_all/heartbeat as unsupported, but still reports `legacy_transport_active`, `order_manager_missing`, and `lifecycle_substrate_missing`

### GREEN
Implement the smallest bounded target lifecycle-control path that satisfies those tests.

## Files
- Create: `docs/plans/2026-04-23-target-lifecycle-controls-slice-plan.md`
- Modify: `src/live/polymarket_submitter.py`
- Modify: `src/live/polymarket_target_adapter.py`
- Modify: `src/live/polymarket_capability_probe.py`
- Modify: `src/live/__init__.py`
- Modify: `tests/live/test_polymarket_submitter.py`
- Modify: `tests/live/test_polymarket_target_adapter.py`
- Modify: `tests/live/test_polymarket_capability_probe.py`
- Modify: `docs/plans/2026-04-23-clob-v2-compat-audit-plan.md`
- Modify: `docs/plans/2026-04-23-external-review-appendix-supplement-plan.md`
- Modify: `docs/runbooks/2026-04-28-clob-cutover-checklist.md`
- Modify: `docs/runbooks/mvp-ops.md`

## Validation

Targeted:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_polymarket_submitter.py tests/live/test_polymarket_target_adapter.py tests/live/test_polymarket_capability_probe.py`

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

## Blockers
- if SDK lifecycle-control methods cannot be isolated behind the target adapter without re-entangling legacy transport
- if supporting `cancel` / `cancel_all` / `heartbeat` would falsely imply that order-manager / WS lifecycle substrate already exists
- if the target runtime opt-in guard cannot keep these new methods fail-closed by default
