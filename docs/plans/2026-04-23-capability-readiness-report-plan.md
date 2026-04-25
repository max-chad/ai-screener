# Capability readiness report plan

> **For Hermes:** continue on `bot/276792-scan-volume-recovery-plan` / `PR #15`. This is the next bounded Phase A1 slice after legacy transport isolation. Keep the probe truthful: describe migration substrate maturity without implying operational live readiness.

## Goal

Extend the Polymarket capability probe so it reports not only compatibility mode (`legacy_only` / `dual_ready` / `target_ready`), but also a more explicit readiness snapshot for the migration substrate: whether the adapter seam exists, whether legacy transport is still active, whether the target adapter is still fail-closed, and whether lifecycle substrate is still missing.

## Why this slice is next

The branch now has:
- explicit adapter protocol/factory,
- a legacy adapter,
- a fail-closed target adapter,
- and isolated legacy transport.

What is still missing is a truthful summary surface that distinguishes:
- compatibility state,
- substrate maturity,
- and actual operational readiness.

Without that, `mode=legacy_only` is technically true but too coarse to show that the seam exists and the next blockers are specifically target capabilities plus lifecycle substrate.

## Architecture

### Report shape
- Keep the existing compatibility mode output.
- Add a nested readiness report that answers:
  - adapter seam present?
  - legacy transport active?
  - legacy transport isolated from submitter?
  - target adapter present?
  - target submit/reconcile/cancel/cancel_all/heartbeat supported?
  - lifecycle substrate present?
  - operationally ready?
  - explicit blockers.

### Detection stance
- Prefer repo-evidence probing from source files, not optimistic runtime assumptions.
- Stay conservative: if lifecycle substrate cannot be proven from repo evidence, report it missing.
- Do not let the presence of a target adapter spike become a false readiness signal.

## Non-goals
- no target adapter functionality expansion,
- no websocket/order-manager implementation,
- no change to executor behavior,
- no change to live safety / fail-closed semantics.

## TDD plan

### RED
Add failing tests that prove:
1. the current repo reports `mode=legacy_only` but readiness stage `bounded_target`,
2. the current repo exposes blockers for active legacy transport, unsupported target operations, and missing lifecycle substrate,
3. a transport-isolated repo without a target adapter reports `transport_isolated_legacy`,
4. a repo without adapter seam evidence reports `legacy_only`,
5. a fully target-ready compatibility fixture can still report `operationally_ready=false` if lifecycle substrate is missing.

### GREEN
Implement the smallest probe extension that makes those tests pass while preserving existing compatibility-mode behavior.

## Files
- Create: `docs/plans/2026-04-23-capability-readiness-report-plan.md`
- Modify: `src/live/polymarket_capability_probe.py`
- Modify: `src/live/__init__.py`
- Modify: `tests/live/test_polymarket_capability_probe.py`
- Modify: `docs/plans/2026-04-23-clob-v2-compat-audit-plan.md`
- Modify: `docs/plans/2026-04-23-external-review-appendix-supplement-plan.md`
- Modify: `docs/runbooks/mvp-ops.md`

## Validation

Targeted:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_polymarket_capability_probe.py`

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

## Blockers
- if the probe cannot distinguish substrate maturity from compatibility mode without importing real SDK/runtime state,
- if the readiness report requires speculative lifecycle assumptions rather than repo evidence,
- if the new report shape would break existing internal callers instead of extending them safely.
