# Plans registry — current vs historical

Updated: 2026-05-19

## Current canonical status

The current alpha hypothesis is closed. Do **not** use older monetization or
trading-readiness plans as active continuation instructions.

Use these files first when evaluating the repository as a research base:

1. `../../README.md` — operator-facing research-base closeout banner and future-hypothesis rule.
2. `../reports/2026-05-19-ai-screener-closeout.md` — final closeout report and preservation guidance.
3. `2026-05-19-weather-official-source-proof-plan.md` — new bounded BUILD_PROOF plan for a weather / official-source hypothesis; not live trading authorization.
4. `2026-05-17-money-extraction-blocker-action-plan.md` — historical evidence trail that led to closeout; not an active roadmap.

## Historical / superseded working plans

Older dated files are kept for provenance, not as active instructions. They must
not be treated as approval to continue the closed alpha hypothesis unless a task
explicitly asks for historical reconstruction.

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
  3. final closeout report
  4. latest `scripts/analyze_money_readiness_snapshot.py --pretty` output

## Current safety truth

As of the 2026-05-19 research-base closeout, all trading/funding/runtime flags
remain fail-closed:

- `paper_execution_authorized=false`
- `live_execution_authorized=false`
- `ready_for_live_submit=false`
- `ready_to_load_funds=false`
- `runtime_policy_eligible=false`
- `runtime_policy_changed=false`
