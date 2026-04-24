# WS market-data + order-state-machine slice plan

> **For Hermes:** this slice landed the bounded market-data and order-state-machine substrate. The follow-on runtime control-plane seam is now seeded separately; neither slice implies operational or cutover readiness while legacy mode and legacy transport remain active.

## Goal

Add the next honest control-plane evidence layer:
- `src/live/ws_market_data.py` with typed market-data parsing, monotonic sequence tracking, best bid/ask maintenance, mid/spread snapshots, trade updates, and activity timestamps
- `src/live/order_state_machine.py` with explicit order lifecycle states, guarded transitions, cancel-request handling, and terminal-state protection

The current repo must still report:
- `mode=legacy_only`
- `legacy_transport_active=true`
- `operationally_ready=false`
- after the follow-on seam, readiness stage may advance to `runtime_control_plane_seeded` while blockers remain `compatibility_mode_legacy_only` and `legacy_transport_active`

## Non-goals

- no websocket networking loop
- no runtime adapter wiring changes
- no default adapter changes
- no real-submit or cancel/replace runtime behavior changes
- no readiness optimism beyond repo evidence

## TDD plan

### RED

1. Add focused tests for `PolymarketMarketDataChannel`.
2. Add focused tests for `OrderStateMachine`.
3. Tighten the current-repo capability probe expectation so only `compatibility_mode_legacy_only` and `legacy_transport_active` remain once the new modules exist.
4. Run targeted pytest and confirm RED before implementation.

### GREEN

1. Implement both pure-data modules with meaningful bounded logic.
2. Export the new public symbols from `src/live/__init__.py`.
3. Re-run targeted pytest until the slice is green.

## Files

- Create: `docs/plans/2026-04-24-ws-market-data-order-state-machine-slice-plan.md`
- Create: `src/live/ws_market_data.py`
- Create: `src/live/order_state_machine.py`
- Modify: `src/live/__init__.py`
- Modify: `tests/live/test_polymarket_capability_probe.py`
- Create: `tests/live/test_ws_market_data.py`
- Create: `tests/live/test_order_state_machine.py`
- Modify: `docs/runbooks/mvp-ops.md`
- Modify: `docs/runbooks/2026-04-28-clob-cutover-checklist.md`
- Modify: relevant Phase A plan docs describing the remaining readiness blockers

## Validation

Targeted:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_ws_market_data.py tests/live/test_order_state_machine.py tests/live/test_polymarket_capability_probe.py`

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

## Blockers

- if the market-data substrate requires a live network loop instead of a pure-data parser/state container
- if the order lifecycle logic cannot stay guarded without changing runtime/order-manager behavior in this slice
- if docs start implying the runtime is operational before legacy mode and legacy transport are retired
