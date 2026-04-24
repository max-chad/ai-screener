# 2026-04-28 CLOB cutover checklist

> **Scope:** operational checklist for the announced Polymarket CLOB V2 cutover around `2026-04-28 11:00 UTC`.

## Why this exists

The current review stack already established four facts that make this a hard operational checkpoint rather than a vague migration reminder:

- CLOB V2 cutover is expected around `2026-04-28 11:00 UTC`.
- backward compatibility is **not** expected after go-live.
- collateral migrates to **pUSD**.
- open orders are expected to be **wiped** during cutover.

At the current PR state, `ai-screener` is still on the legacy venue path and real resting-order submission is intentionally fail-closed. That is the correct safety posture, but it still needs an explicit cutover checklist.

## Current known repo status before cutover

As of PR `#15`:

- capability probe exists:
  - `src/live/polymarket_capability_probe.py`
- migration seam exists:
  - `src/live/polymarket_adapter_protocol.py`
  - `src/live/polymarket_legacy_adapter.py`
- bounded target submit/reconcile/cancel/cancel_all/heartbeat exists through the SDK client path, but `AI_SCREENER_POLYMARKET_ENABLE_TARGET_ADAPTER_RUNTIME=true` is required before the runtime can use it.
- `src/live/order_manager.py`, `src/live/ws_user_channel.py`, `src/live/heartbeat_watchdog.py`, `src/live/ws_market_data.py`, `src/live/order_state_machine.py`, and `src/live/runtime_control_plane.py` now seed a bounded control-plane substrate plus an explicit runtime seam: open-order ledger / terminal-state / cancel-request tracking, typed user-event parsing with sequence/activity tracking, heartbeat sent/ack/activity classification, top-of-book market-data state, guarded lifecycle transitions, equivalent-order dedupe, heartbeat gating, cancel/replace pending state, cancel-all marking, and reconnect reconciliation blocking.
- the readiness probe now reports runtime control-plane presence/wiring plus cancel/replace and reconnect reconciliation evidence, but the branch still blocks on `compatibility_mode_legacy_only` and `legacy_transport_active`.
- Phase A1 is closed only as a substrate checkpoint at `08701de` plus the follow-up scan-volume observability checkpoint; `operationally_ready=false` remains binding.
- legacy submitter path still exists and still uses manual auth/signing under the hood.
- real `live_canary` submit is intentionally blocked with `resting_order_mode_unsupported` until legacy transport is retired and the seeded runtime control-plane seam is promoted through a target-runtime cutover path.

This means the repo is in a **safe but not cutover-ready** state.

## Pre-cutover checklist

Complete these before any attempt to rely on Polymarket trading after the cutover window.

### 1) Confirm venue capability state
Run:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_polymarket_capability_probe.py`
- optionally run a local probe script/import against `src.live.polymarket_capability_probe`.

Must confirm:
- whether runtime still reports `legacy_only`, `dual_ready`, or `target_ready`
- whether manual REST signing is still present in the live submit path
- whether readiness now reflects the seeded order-manager + user-state + heartbeat-watchdog + market-data + order-state-machine + runtime-control-plane seam while still honestly blocking on `legacy_only` and `legacy_transport_active`

### 2) Treat `legacy_only` as a blocker for post-cutover real trading
If the probe still says `legacy_only`:
- do **not** enable real submit,
- keep `AI_SCREENER_EXECUTOR_DRY_RUN=true`,
- treat post-cutover live trading as blocked until the legacy transport is retired and the remaining lifecycle blockers are verified away.

### 3) Confirm no operator is relying on surviving open orders
Because the cutover is expected to wipe open orders:
- do not assume any pre-cutover order remains live afterward,
- do not plan any strategy that depends on inherited resting inventory in the book,
- after cutover, rebuild state from fresh venue queries only.

### 4) Confirm collateral assumptions are no longer legacy-only
Because collateral is expected to move to `pUSD`:
- re-check all docs/runbooks/env assumptions that mention collateral or allowances,
- do not treat old collateral approval assumptions as valid without re-verification,
- do not enable real submit on stale allowance assumptions.

### 5) Keep real submit fail-closed until all of these are true
Do **not** remove the current `resting_order_mode_unsupported` block until:
- target adapter path exists,
- capability mode is no longer `legacy_only`,
- legacy transport is retired,
- venue auth/collateral flow is verified against current docs,
- the seeded runtime control-plane seam is promoted into the target runtime path,
- cancel/replace and cancel-all discipline remain explicit and tested,
- reconnect reconciliation remains explicit and tested.

## Day-of-cutover checklist

### Before the window
- keep `AI_SCREENER_EXECUTOR_DRY_RUN=true`
- confirm latest branch/PR state is deployed intentionally
- capture one final pre-cutover capability report / repo state note

### During the window
- do not place real submit attempts from this runtime
- assume any prior open orders are invalidated unless the venue proves otherwise
- do not trust cached order state

### After the window
Re-verify from scratch:
- capability probe status
- auth/collateral assumptions
- adapter selection assumptions
- whether the order/create/reconcile flow still matches repo expectations

If any of those are unclear, remain in dry-run.

## Post-cutover acceptance gate

Only consider the runtime post-cutover candidate-ready when all are true:

1. capability state is no longer `legacy_only`
2. target adapter path is exercised by tests or a bounded smoke path
3. collateral/allowance expectations are verified against current docs/runtime
4. no code path assumes pre-cutover open orders survived
5. real submit remains fail-closed unless lifecycle infrastructure is actually present

## Recommended verification commands

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

Migration/capability-specific:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_polymarket_capability_probe.py`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_polymarket_legacy_adapter.py`

## Hard blockers

Stop and keep dry-run if any of these is true:

- capability probe still reports `legacy_only`
- target adapter is missing or unverified
- pUSD/allowance flow is still inferred rather than checked
- post-cutover order state cannot be reconstructed cleanly
- any operator wants to rely on pre-cutover resting orders surviving

## Bottom line

Until legacy transport is retired and the seeded runtime control-plane seam is promoted into a verified target runtime path, the correct post-cutover stance is:

- **research/dry-run may continue**,
- **real submit stays blocked**,
- and any attempt to treat the old legacy submit path as cutover-ready is an operational error.
