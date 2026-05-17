# Plans registry — current vs historical

Updated: 2026-05-17

## Current canonical plan set

Use these files first when continuing monetization / trading-readiness work:

1. `2026-05-16-monetization-action-plan-and-local-ci.md` — canonical active roadmap for PR #32 and local/self-hosted CI validation.
2. `2026-05-16-paper-pnl-lcb-and-hyperliquid-coverage-plan.md` — paper PnL / LCB and Hyperliquid coverage requirements; baseline PR references are historical, but the implementation status is audited in `2026-05-17-plan-implementation-audit.md`.
3. `2026-05-16-trading-readiness-blocker-burndown.md` — blocker ordering and safety boundaries; baseline PR references are historical, but current implementation truth is audited in `2026-05-17-plan-implementation-audit.md`.
4. `2026-05-17-plan-implementation-audit.md` — current branch-vs-plan audit and remaining blockers.

## Historical / superseded working plans

Older dated files are kept for provenance, not as active instructions. Prefer the current canonical set above unless a task explicitly asks for historical reconstruction.

Notable superseded groups:

- 2026-04 live/runtime/execution substrate plans: mostly superseded by later fail-closed runtime-control and trading-readiness boundary work.
- 2026-05-02 through 2026-05-14 evidence-chain roadmaps: superseded by the merged monetization/local-CI/action plans and later PR #31/#32 implementation slices.
- `alpha_factory_current_slice.md`: historical PR #25 closeout/status artifact; not the current active slice.

## Cleanup policy

- Do not delete old plans casually; they are audit/provenance artifacts.
- Do not treat stale PR numbers/branches inside historical files as current truth.
- Before continuing work, check:
  1. `git status --short --branch`
  2. current PR body/state
  3. `2026-05-17-plan-implementation-audit.md`
  4. latest `scripts/analyze_money_readiness_snapshot.py --pretty` output

## Current safety truth

As of PR #32 / `bot/20260517-paper-pnl-lcb-proof`, all trading/funding/runtime flags remain fail-closed:

- `paper_execution_authorized=false`
- `live_execution_authorized=false`
- `ready_for_live_submit=false`
- `ready_to_load_funds=false`
- `runtime_policy_eligible=false`
- `runtime_policy_changed=false`
