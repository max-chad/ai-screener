# Runtime control-plane seam slice plan

> **For Hermes:** bounded Phase A1 seam after the order-manager, user-channel, heartbeat-watchdog, market-data, and order-state-machine substrate slices. Seed runtime control-plane evidence without networking, without default live-submit enablement, and without claiming cutover readiness.

## Goal

Add a pure data/state `RuntimeControlPlane` that can be injected into the executor for explicit runtime evidence:
- equivalent open-order dedupe before submit
- heartbeat stale submit gate
- cancel/replace pending guard
- cancel-all state marking
- reconnect reconciliation block/clear cycle

The executor should remain fail-closed and opt-in:
- default `adapter_kind` stays `legacy`
- `enable_target_adapter_runtime` stays `false`
- `dry_run` stays `true`
- real live submit remains blocked by existing explicit readiness/credential/operator gates

## Non-goals

- no websocket/networking loop
- no SDK/client construction
- no real cancel/replace API calls
- no legacy transport removal
- no `run_cycle.py` default config change
- no live/cutover readiness claim

## TDD plan

### RED

1. Add `tests/live/test_runtime_control_plane.py` for dedupe, heartbeat stale block, cancel/replace pending, cancel-all, reconnect sync, and record/reconcile consistency.
2. Extend executor tests for missing required control-plane, pre-submit runtime block, and successful submit/reconcile recording.
3. Extend capability-probe tests for runtime control-plane fields, blockers, and target-ready fixtures with and without runtime seam evidence.
4. Run targeted pytest and confirm RED.

### GREEN

1. Implement `src/live/runtime_control_plane.py` as pure state over injected `OrderManager`, `OrderStateMachine`, and optional `HeartbeatWatchdog`.
2. Wire `execute_live_order(..., runtime_control_plane=...)` behind `require_runtime_control_plane_readiness`.
3. Update the capability probe to read runtime-control-plane and executor source evidence.
4. Export public runtime control-plane symbols from `src/live/__init__.py`.

## Validation

Targeted:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_runtime_control_plane.py tests/live/test_polymarket_executor.py tests/live/test_polymarket_capability_probe.py`

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

## Current blockers

After this seam, the repo is still non-operational for real trading:
- `mode=legacy_only`
- `legacy_transport_active=true`
- `operationally_ready=false`
- readiness blockers remain `compatibility_mode_legacy_only` and `legacy_transport_active`

This slice changes runtime evidence from "substrate only" to "runtime control-plane seam seeded/wired"; it does not remove the legacy cutover blockers.
