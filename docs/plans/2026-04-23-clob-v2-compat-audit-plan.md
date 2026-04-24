# CLOB V2 compatibility audit and migration design

> **For Hermes:** execute this on `bot/276792-scan-volume-recovery-plan` as the Workstream 0 compatibility/design slice from `docs/plans/2026-04-23-external-review-synthesis-plan.md`. Keep the first pass audit-first and fail-closed: document current legacy touchpoints, define the migration seam, and land targeted compatibility probes before attempting a full runtime cutover.

## Goal

Make the repo’s Polymarket venue integration legible and migratable by auditing every current legacy touchpoint, grounding the expected target behavior against the current docs, and defining a low-blast-radius migration seam toward the current CLOB / SDK flow.

## Why this slice is next

The current PR has already closed three P0 safety slices:
- real submit no longer silently falls back to midpoint pricing,
- fake-client submitter balance checks are hermetic,
- real submit now fails closed unless basic freshness / duplicate / exposure readiness checks are present.

That leaves the other major Phase A item from the umbrella plan still open:
- **CLOB V2 compatibility audit and migration design**.

The external review is right that the venue integration remains a near-term operational risk. Before deeper execution work (WS order manager, lifecycle, multi-leg trading), we need a crisp map of what exactly is still legacy and what the target SDK/docs expect now.

## Evidence gathered in this session

### Current repo touchpoints

1. `pyproject.toml`
   - pinned dependency: `py-clob-client>=0.34.6,<0.35`

2. `src/live/polymarket_submitter.py`
   - `_build_clob_client()` still imports:
     - `py_clob_client.client.ClobClient`
     - `py_clob_client.clob_types.ApiCreds`
     - `py_clob_client.signer.Signer`
   - still owns payload normalization, retry/error mapping, balance checks, and `OrderArgs` creation
   - now delegates manual REST/auth/signing to `src/live/polymarket_legacy_transport.py`
   - `_build_order_args_factory()` still defaults to `OrderType.GTC`
   - `_resolve_order_nonce()` still branches on `signature_type`

3. `src/live/polymarket_legacy_transport.py`
   - owns manual `POLY_*` auth headers for legacy REST calls
   - serializes signed order bodies for legacy `POST /order`
   - owns legacy requester-based `GET /orders/{id}` reconcile flow

4. `src/live/polymarket_executor.py`
   - still assumes the current submitter/reconciler abstraction and legacy request/response shape

### Current official docs signals observed via live fetches

Using live terminal fetches against `docs.polymarket.com` on 2026-04-23:

1. `https://docs.polymarket.com/trading/orders/create`
   - resolves successfully and states that:
     - BUY orders require **pUSD allowance**
     - SELL orders require conditional token allowance
     - the SDK handles **EIP-712 signing and submission**
     - order types include **GTC, GTD, FOK, FAK**

2. `https://docs.polymarket.com/trading/orders/cancel`
   - resolves successfully and exposes cancel flows including:
     - cancel single order
     - cancel multiple orders
     - cancel all orders

3. Doc navigation text in current Mintlify output references:
   - **Market Channel** (WebSocket orderbook/price/trade data)
   - **User Channel** (authenticated order/trade updates)
   - **heartbeat** / `send-heartbeat`

4. The cutover guidance referenced by the appendix states that:
   - the planned cutover is **2026-04-28 around 11:00 UTC**
   - **backward compatibility is not expected** after go-live
   - collateral migrates to **pUSD**
   - **open orders are expected to be wiped** during the cutover window

These observations reinforce the review’s core point: the official platform story is broader and more structured than the repo’s current single submit/reconcile path.

## Audit summary

### What is already good enough to preserve

- The repo already has a clean submitter/executor seam.
- Recent safety slices intentionally made real submit more fail-closed, not looser.
- The live path is now easier to test and less likely to trade silently on weak defaults.

### What is clearly legacy and risky

1. Dependency pin locked to older `py-clob-client` line.
2. Manual `_auth_headers()` logic embedded in the critical submitter path.
3. REST submit/reconcile flow modeled around the existing `/order` + `/orders/{id}` assumptions.
4. No explicit compatibility layer that would let the repo support both current and target client flows during migration.
5. No dedicated audit tests/probes asserting current venue expectations in one place.

## Architecture for the migration seam

Do **not** replace the entire live stack in one shot.

Instead create a compatibility seam with three layers:

### Layer 1 — venue capability probe

A small probe module should answer:
- which SDK/client path is available,
- whether required client imports succeed,
- whether expected endpoints / auth patterns still respond as expected,
- whether the runtime is in legacy-only, dual-compatible, or target-ready mode.

### Layer 2 — transport abstraction

Split live order operations into explicit operations:
- build order intent
- sign order intent
- submit order
- reconcile order
- cancel order(s)
- heartbeat

The goal is to stop letting `polymarket_submitter.py` own the entire legacy contract inline.

### Layer 3 — client adapter(s)

Support two explicit adapters during migration:
- `legacy_clob_adapter`
- `target_clob_adapter`

Both should implement the same internal protocol so the executor/order-manager work that follows does not care which adapter is active.

## Files to modify

First-pass audit/design slice:
- Create: `docs/plans/2026-04-23-clob-v2-compat-audit-plan.md`
- Create: `docs/runbooks/2026-04-28-clob-cutover-checklist.md`
- Create: `src/live/polymarket_capability_probe.py`
- Create: `tests/live/test_polymarket_capability_probe.py`

Likely later migration seam files:
- Modify: `src/live/polymarket_submitter.py`
- Modify: `src/live/polymarket_executor.py`
- Create: `src/live/polymarket_adapter_protocol.py`
- Create: `src/live/polymarket_legacy_adapter.py`
- Create: `src/live/polymarket_target_adapter.py`

## Planned TDD slices

### Slice 1 — codify the legacy touchpoint audit

Add tests that prove a capability probe can report:
- legacy client import availability
- signer import availability
- clob types import availability
- whether manual REST signing path is still configured in this repo
- whether the runtime is effectively `legacy_only`

Implement a probe module that returns a compact capability report object.

### Slice 2 — define the migration protocol

Add tests for a narrow internal protocol covering:
- submit
- reconcile
- cancel
- cancel-all
- heartbeat

Do not move the whole runtime yet; only define the interface and a legacy adapter stub that wraps current behavior.

### Slice 3 — isolate manual auth/signing behind the adapter

Refactor the current submitter so `_auth_headers()` and legacy order serialization are no longer the public critical path. They should sit behind the legacy adapter.

**Landed on PR #15:**
- `src/live/polymarket_legacy_transport.py` now owns legacy signed-order serialization, manual `POLY_*` headers, `POST /order`, and requester-based `GET /orders/{id}` reconcile calls.
- `src/live/polymarket_submitter.py` now delegates submit/reconcile requester paths through that transport module instead of owning the legacy REST contract inline.
- `src/live/polymarket_capability_probe.py` remains truthful by tracking manual-signing markers in the new transport module, so the repo still reports `legacy_only` rather than pretending the migration is complete.

### Slice 4 — target-adapter spike

Create a non-default target adapter that is allowed to be feature-incomplete at first, but must compile and expose the same protocol. This is where the actual SDK V2 migration will later land.

**Landed on PR #15:**
- `src/live/polymarket_target_adapter.py` exists as a protocol-compliant fail-closed spike.
- `src/live/polymarket_adapter_factory.py` makes `legacy` vs `target` selection explicit in runtime.

## Checkpoint after PR #15 order-manager substrate first slice

**Phase A1 closeout checkpoint:** The substrate lane is closed for planning at `08701de` plus this follow-up checkpoint. The active capability-probe contract remains `mode=legacy_only`, `stage=runtime_control_plane_seeded`, `operationally_ready=false`, and blockers `compatibility_mode_legacy_only` / `legacy_transport_active`; do not reinterpret this checkpoint as cutover readiness.

The branch now has a concrete sixth Phase A1 substrate increment:

- `src/live/polymarket_adapter_factory.py` selects `legacy` vs `target` adapters explicitly.
- `src/live/polymarket_target_adapter.py` exposes bounded `submit`, `reconcile`, `cancel`, `cancel_all`, and `heartbeat` support behind the target seam.
- `src/live/polymarket_executor.py` defaults through the adapter factory when submitter/reconciler injections are not provided, and can now optionally write submit/reconcile transitions into an injected order manager without changing default runtime behavior.
- explicit submitter/reconciler override paths are wrapped by `build_legacy_polymarket_adapter(...)`, so executor runtime still crosses the adapter boundary even in test override mode.
- `src/live/polymarket_legacy_transport.py` owns the legacy manual REST/auth/signing contract (`POLY_*` headers, signed body serialization, `POST /order`, requester-based `GET /orders/{id}`).
- `src/live/polymarket_submitter.py` contains bounded target SDK surfaces for `submit` / `reconcile` plus lifecycle-control helpers that call `client.cancel(...)`, `client.cancel_all()`, and `client.post_heartbeat(...)` without re-entangling legacy transport.
- `src/live/order_manager.py` now seeds the lifecycle substrate with an explicit open-order ledger, terminal-state tracking, and cancel-request tracking for submitted orders.
- `src/live/ws_user_channel.py`, `src/live/heartbeat_watchdog.py`, `src/live/ws_market_data.py`, and `src/live/order_state_machine.py` now extend that into a bounded control-plane substrate with typed user events, heartbeat classification, top-of-book market-data state, and guarded lifecycle transitions.
- `src/live/runtime_control_plane.py` now seeds a pure state runtime seam over the order manager, order state machine, and optional heartbeat watchdog for equivalent-order dedupe, heartbeat gating, cancel/replace pending state, cancel-all marking, and reconnect reconciliation blocking.
- `src/live/polymarket_executor.py` can consult and record through an injected `RuntimeControlPlane` behind explicit opt-in without changing default runtime behavior.
- `src/live/polymarket_capability_probe.py` now distinguishes `bounded_target`, `control_plane_seeded`, and `runtime_control_plane_seeded`, so the repo can honestly say the runtime seam exists while still blocking readiness on `legacy_only` and `legacy_transport_active`.
- Default runtime behavior remains on `legacy`; real live submit still fails closed on `resting_order_mode_unsupported` until legacy transport is retired and the seeded seam is promoted through a target-runtime cutover path.

This does **not** make the repo target-ready yet. It means the runtime now crosses the migration seam by default, the legacy transport contract is isolated, the order-manager / user-channel / heartbeat-watchdog / market-data / order-state-machine substrate is seeded, and the runtime control-plane seam is present behind explicit injection. The remaining readiness blockers are still legacy compatibility mode plus active legacy transport, so the next wave should stay artifact-only until a separate cutover plan retires those blockers.

## Validation

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

Targeted checks for this audit/design slice:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_polymarket_legacy_transport.py tests/live/test_polymarket_submitter.py tests/live/test_polymarket_target_adapter.py tests/live/test_polymarket_capability_probe.py tests/live/test_polymarket_legacy_adapter.py tests/live/test_polymarket_executor.py tests/test_run_cycle.py`
- optional live probe script run in non-trading mode

## Success criteria

This compatibility slice is successful when:
1. every current legacy touchpoint is enumerated in code or docs, not only implied,
2. the repo has a capability probe that can say `legacy_only` / `dual_ready` / `target_ready`,
3. the migration seam is defined before any deeper runtime refactor,
4. future WS/lifecycle/multi-leg work can target the adapter protocol instead of hard-coding the current submitter contract.

## Blocker criteria

Stop and report if any of these is true:
- the current official SDK/client expectations cannot be verified from available docs/runtime evidence,
- the target client flow requires a broader auth/collateral model break than an adapter seam can safely hide,
- there is no practical way to support legacy and target adapters side-by-side during migration.

## Immediate next execution order

1. Keep `docs/runbooks/2026-04-28-clob-cutover-checklist.md` current so the dated migration window is handled operationally, not only architecturally.
2. The bounded target-adapter control surface and seeded order manager now exist behind explicit fail-closed runtime boundaries, so the remaining blockers are no longer generic adapter-method gaps.
3. With websocket/user-channel + heartbeat-watchdog + market-data + order-state-machine + runtime-control-plane seam evidence now present, move next to legacy transport retirement and target-runtime promotion instead of treating the seeded seam alone as live readiness.
4. Only treat the probe as operationally ready once compatibility mode, target capabilities, order-manager substrate, and the remaining lifecycle substrate all converge together.
