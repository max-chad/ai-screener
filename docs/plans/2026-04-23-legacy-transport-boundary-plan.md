# Legacy transport boundary plan

> **For Hermes:** continue on `bot/276792-scan-volume-recovery-plan` / `PR #15`. This is the next bounded Phase A1 migration slice after legacy adapter override isolation. Keep the blast radius narrow and preserve fail-closed live behavior.

## Goal

Move the legacy manual REST/auth/signing contract out of `src/live/polymarket_submitter.py` into a dedicated legacy transport module so the submitter no longer owns `_auth_headers()`, signed order serialization, or the legacy `/order` and `/orders/{id}` request shape inline.

## Why this slice is next

The repo already has:
- a capability probe,
- a runtime adapter protocol,
- `legacy` and `target` adapters,
- executor-level adapter routing,
- and override paths that no longer bypass the adapter seam.

What still remains mixed is the transport contract itself:
- `polymarket_submitter.py` still owns manual L2 header construction,
- it still serializes signed order payloads inline,
- and it still embeds the legacy REST `/order` + `/orders/{id}` flow.

That means the adapter seam exists, but the legacy transport contract is still sitting in the submitter instead of behind a dedicated substrate module.

## Architecture

### Runtime target
- `polymarket_submitter.py` should keep payload normalization, client construction, balance checks, and retry/error mapping.
- A new `src/live/polymarket_legacy_transport.py` module should own:
  - signed order body serialization,
  - manual `POLY_*` auth headers,
  - legacy `POST /order`,
  - legacy `GET /orders/{id}` reconcile path.
- Capability probing must remain truthful after the move; it must still detect that the repo is legacy/manual-signing based even if the markers are no longer inside `polymarket_submitter.py`.

### Minimal implementation shape
- add a small transport config/error surface in the new module,
- delegate submitter/reconciler REST calls through that module,
- keep external builder behavior unchanged,
- update capability probe/tests/docs to track the new location of legacy manual-signing markers.

## Non-goals
- no target/V2 adapter functionality expansion,
- no websocket/order-manager/lifecycle work,
- no change to fail-closed resting-order posture,
- no dependency-pin bump yet.

## TDD plan

### RED
Add failing tests that prove:
1. the new legacy transport module can POST `/order` with signed headers and idempotency key,
2. the new legacy transport module can GET `/orders/{id}` with signed headers,
3. `build_polymarket_submitter()` delegates the REST submit path through the transport module,
4. `build_polymarket_reconciler()` delegates the requester-based reconcile path through the transport module,
5. the capability probe still reports the repo as `legacy_only` even after manual signing moves out of `polymarket_submitter.py`.

### GREEN
Implement the smallest refactor that makes those tests pass without changing outward runtime semantics.

## Files
- Create: `src/live/polymarket_legacy_transport.py`
- Modify: `src/live/polymarket_submitter.py`
- Modify: `src/live/polymarket_capability_probe.py`
- Modify: `src/live/__init__.py`
- Create: `tests/live/test_polymarket_legacy_transport.py`
- Modify: `tests/live/test_polymarket_submitter.py`
- Modify: `tests/live/test_polymarket_capability_probe.py`
- Modify: `docs/plans/2026-04-23-clob-v2-compat-audit-plan.md`
- Modify: `docs/plans/2026-04-23-external-review-appendix-supplement-plan.md`
- Modify: `docs/runbooks/mvp-ops.md`

## Validation

Targeted:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_polymarket_legacy_transport.py tests/live/test_polymarket_submitter.py tests/live/test_polymarket_capability_probe.py tests/live/test_polymarket_legacy_adapter.py tests/live/test_polymarket_executor.py`

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

## Blockers
- if the move forces a broader public API break in submitter builders,
- if the capability probe can no longer truthfully distinguish legacy-only mode after the refactor,
- if the new module weakens or obscures current fail-closed error semantics.
