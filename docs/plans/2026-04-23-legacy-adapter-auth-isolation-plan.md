# Legacy adapter auth/signing isolation plan

> **For Hermes:** continue on `bot/276792-scan-volume-recovery-plan` / `PR #15`. This is the next bounded Phase A1 migration slice after the target-adapter spike. Keep the blast radius narrow and preserve fail-closed runtime behavior.

## Goal

Make the live executor talk only to adapter interfaces, not directly to legacy submitter/reconciler builders, so the legacy manual auth/signing REST contract sits behind the legacy adapter boundary in normal runtime flow.

## Why this slice is next

The repo already has:
- capability probe
- adapter protocol
- legacy adapter
- target adapter spike
- adapter factory used by default runtime when no overrides are injected

But `execute_live_order()` still knows about direct legacy submitter/reconciler builders for partial override paths. That means the adapter seam is real, but not yet the sole live-execution boundary.

## Architecture

### Runtime target
- `execute_live_order()` should always execute through an adapter object.
- Default runtime still selects `legacy` via factory.
- Test/runtime override paths should be wrapped as a **legacy override adapter**, not routed by calling submitter/reconciler builders directly in the executor.

### Implementation approach
- extend `src/live/polymarket_legacy_adapter.py` with a helper that can build a legacy adapter from optional override submitter/reconciler callables
- remove executor’s direct dependency on `build_polymarket_submitter()` / `build_polymarket_reconciler()`
- keep all existing behavior the same from the outside

## Non-goals
- no new target/V2 functionality
- no manual REST signing extraction into a separate transport module yet
- no capability-probe mode change
- no lifecycle/heartbeat/order-manager work yet

## TDD plan

### RED
Add failing tests that prove:
1. a legacy override adapter can wrap explicit submitter/reconciler callables
2. executor uses the legacy override adapter path when submitter/reconciler overrides are supplied
3. default adapter-factory path remains unchanged

### GREEN
Implement the minimum refactor so runtime always crosses the adapter boundary.

Landed behavior for this slice:
- `execute_live_order()` now always executes through an adapter object.
- default runtime still chooses adapter kind via `build_polymarket_adapter(...)`.
- explicit submitter/reconciler overrides are wrapped through `build_legacy_polymarket_adapter(...)` instead of calling legacy builders directly inside the executor.
- this keeps the legacy manual auth/signing REST path behind the legacy adapter boundary in normal runtime flow.

## Validation

Targeted:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_polymarket_legacy_adapter.py tests/live/test_polymarket_executor.py`

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

## Blockers
- if preserving current test override ergonomics requires keeping direct builder usage in executor
- if the wrapper adapter introduces ambiguity about which adapter kind is active in real runtime
- if the refactor changes any fail-closed submit/reconcile behavior beyond the adapter-boundary cleanup
