# Order manager substrate first slice plan

> **For Hermes:** continue on `bot/276792-scan-volume-recovery-plan` / `PR #15`. This is the next bounded Phase A1 slice after target lifecycle controls. Materialize the first real lifecycle substrate without pretending the repo is operationally live-ready.

## Goal

Create the first honest `order_manager.py` substrate slice: an in-memory open-order ledger with terminal-state tracking and cancel-request tracking, plus a minimal executor hook that records submit/reconcile transitions when an order manager is provided.

## Why this slice is next

The branch already has:
- adapter protocol/factory,
- isolated legacy transport,
- bounded target submit/reconcile/cancel/cancel-all/heartbeat,
- and readiness reporting that currently still blocks on `order_manager_missing` / `lifecycle_substrate_missing`.

Now the correct next move is to stop treating `order_manager.py` as a docs-only placeholder and seed the actual lifecycle substrate.

## Architecture

### Runtime rules
- `legacy` remains the default adapter.
- target runtime remains fail-closed by default.
- real `live_canary` submit remains blocked by `resting_order_mode_unsupported` until broader lifecycle substrate exists.
- this slice must **not** claim WS/user-channel/heartbeat-watchdog readiness.

### Implementation shape
- create `src/live/order_manager.py` with:
  - `ManagedOrder` record
  - explicit lifecycle state / terminal helpers
  - open-order ledger storage
  - cancel-request tracking
  - reconcile transition handling
  - a substrate capability constant for probe introspection
- wire `execute_live_order(...)` with an optional `order_manager` parameter:
  - record submission after `order_id` is obtained
  - record reconcile payload when reconciliation succeeds
  - leave behavior unchanged when no order manager is supplied
- upgrade capability probe so it no longer treats mere file existence as full lifecycle readiness:
  - detect seeded order-manager capabilities separately
  - keep lifecycle readiness false until heartbeat watchdog + user channel + other markers exist
  - add a new readiness stage for this seeded substrate state if useful

## Non-goals
- no websocket user channel yet
- no heartbeat watchdog yet
- no cancel/replace orchestration loop yet
- no persistent storage / restart recovery yet
- no default runtime switch away from legacy

## TDD plan

### RED
Add failing tests that prove:
1. `OrderManager` records submitted orders into an active ledger
2. reconcile payloads move orders into terminal states when appropriate
3. cancel requests are tracked explicitly before terminal cancel/fill resolution
4. executor can optionally write submit/reconcile transitions into an injected order manager without changing default behavior
5. capability/readiness reporting for the current repo shifts from `order_manager_missing` to more honest downstream blockers (for example missing user-channel / heartbeat-watchdog integration), while `operationally_ready` stays `false`

### GREEN
Implement the smallest order-manager substrate that satisfies those tests.

## Files
- Create: `docs/plans/2026-04-23-order-manager-substrate-slice-plan.md`
- Create: `src/live/order_manager.py`
- Modify: `src/live/polymarket_executor.py`
- Modify: `src/live/polymarket_capability_probe.py`
- Modify: `src/live/__init__.py`
- Create: `tests/live/test_order_manager.py`
- Modify: `tests/live/test_polymarket_executor.py`
- Modify: `tests/live/test_polymarket_capability_probe.py`
- Modify: `docs/plans/2026-04-23-clob-v2-compat-audit-plan.md`
- Modify: `docs/plans/2026-04-23-external-review-appendix-supplement-plan.md`
- Modify: `docs/runbooks/2026-04-28-clob-cutover-checklist.md`
- Modify: `docs/runbooks/mvp-ops.md`

## Validation

Targeted:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_order_manager.py tests/live/test_polymarket_executor.py tests/live/test_polymarket_capability_probe.py`

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

## Blockers
- if a seeded order manager would falsely collapse `lifecycle_substrate_missing` into a green state without WS/user/heartbeat support
- if executor integration requires a much broader persistence/runtime contract change than a bounded optional hook
- if order-state semantics cannot be made testable without already introducing a full state machine / websocket stack
