# Target adapter spike + adapter-factory seam plan

> **For Hermes:** continue on `bot/276792-scan-volume-recovery-plan` / `PR #15`. This is the next Phase A1 substrate slice after the Phase A0 honesty gates. Keep runtime fail-closed and preserve the current legacy behavior by default.

## Goal

Move the live execution path one step closer to an actual migration seam by:

1. routing the default runtime through an explicit adapter factory,
2. isolating the legacy path behind `LegacyPolymarketAdapter`, and
3. adding a non-default `TargetPolymarketAdapter` spike that compiles, implements the shared protocol, and fails closed until real V2 behavior exists.

## Why this slice is next

The repo already has:
- a capability probe,
- an adapter protocol,
- a legacy adapter wrapper,
- and cutover runbooks.

But the real executor path still mostly thinks in terms of direct submitter/reconciler functions. That means the seam exists in files, but not yet in the default runtime path.

This slice closes that gap with minimal blast radius.

## Architecture

### Runtime rules
- default adapter kind stays `legacy`
- target adapter is opt-in only
- target adapter must not imply readiness; it should block explicitly when selected
- direct `submitter=` / `reconciler=` injections in tests remain supported

### New pieces
- `src/live/polymarket_target_adapter.py`
  - protocol-compatible stub
  - explicit unsupported operations
  - zero readiness theater
- `src/live/polymarket_adapter_factory.py`
  - chooses `legacy` or `target`
  - validates adapter kind strictly
- `src/live/polymarket_executor.py`
  - default path uses the factory when no submitter/reconciler are injected
  - blocks cleanly if selected adapter cannot submit/reconcile
- `src/live/__init__.py`
  - export new factory/target adapter symbols

## Non-goals
- no real V2 auth/collateral/order implementation yet
- no WS/user-channel/heartbeat substrate yet
- no removal of legacy manual signing yet
- no change to default live behavior beyond going through the adapter seam

## TDD plan

### RED
Add/keep failing tests for:
- target adapter capabilities and unsupported operations
- adapter factory selecting legacy vs target
- executor using adapter factory by default
- executor fail-closing when `adapter_kind="target"`

### GREEN
Implement the smallest code needed to:
- compile the target adapter spike
- route default runtime via the factory
- preserve legacy/default behavior

## Validation

Targeted:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_polymarket_target_adapter.py tests/live/test_polymarket_adapter_factory.py tests/live/test_polymarket_executor.py tests/live/test_polymarket_legacy_adapter.py`

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

## Blockers
- if executor refactoring forces widespread changes to submitter semantics instead of a narrow seam
- if target adapter presence accidentally changes capability probe / runbook messaging to look post-cutover ready when it is not
- if default legacy runtime behavior diverges from current tested behavior
