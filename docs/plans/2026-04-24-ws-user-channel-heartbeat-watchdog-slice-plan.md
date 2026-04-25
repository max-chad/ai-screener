# WS user-channel + heartbeat-watchdog substrate slice plan

> **For Hermes:** continue on `bot/276792-scan-volume-recovery-plan` / `PR #15`. This is the next bounded Phase A1 slice after the seeded order-manager substrate. Remove only the `user_channel_missing`, `heartbeat_watchdog_missing`, and `lifecycle_substrate_missing` blockers by adding real bounded substrate code.

## Goal

Create the next honest lifecycle substrate increment:
- `src/live/ws_user_channel.py` with typed user-event parsing, monotonic sequence/activity tracking, and optional `OrderManager` reconcile integration
- `src/live/heartbeat_watchdog.py` with bounded heartbeat sent/ack/activity tracking plus stale/degraded status classification

The repo must still report `operationally_ready=false` because compatibility remains `legacy_only` and the legacy transport is still active.

## Downstream status

Follow-on pure-data slices now add `src/live/ws_market_data.py` and `src/live/order_state_machine.py`, so the seeded control-plane substrate evidence extends beyond user-channel + heartbeat alone. The current repo still remains non-operational because `mode=legacy_only`, `legacy_transport_active=true`, and runtime cancel/replace wiring is still downstream.

## Non-goals

- no runtime websocket networking loop
- no switch away from `legacy` adapter defaults
- no weakening of fail-closed `resting_order_mode_unsupported`
- no removal of legacy transport blockers
- no WS market-data substrate
- no cancel/replace orchestration or full lifecycle state machine

## Files

- Create: `docs/plans/2026-04-24-ws-user-channel-heartbeat-watchdog-slice-plan.md`
- Create: `src/live/ws_user_channel.py`
- Create: `src/live/heartbeat_watchdog.py`
- Modify: `src/live/__init__.py`
- Modify: `tests/live/test_polymarket_capability_probe.py`
- Create: `tests/live/test_ws_user_channel.py`
- Create: `tests/live/test_heartbeat_watchdog.py`
- Modify: `docs/runbooks/mvp-ops.md`
- Modify: `docs/runbooks/2026-04-28-clob-cutover-checklist.md`

## Validation

Targeted:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_ws_user_channel.py tests/live/test_heartbeat_watchdog.py tests/live/test_order_manager.py tests/live/test_polymarket_capability_probe.py`

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

## Blockers

- if user-channel parsing needs live network/runtime assumptions instead of a bounded pure-data substrate
- if heartbeat state classification cannot stay honest without implying real operational maker readiness
- if order-manager integration requires broader persistence or reconnect recovery work than this slice allows
