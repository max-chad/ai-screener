# Agent Operating Guide

## Mission

Work on ai-screener as an evidence-first trading research system. The agent's job is to improve the pipeline that finds and proves Polymarket edge, not to bypass risk gates or rush live execution.

## Source-of-truth docs

Read these before substantial work:

1. `PRODUCT_GOAL.md` — what the product is trying to become.
2. `ROADMAP.md` — staged implementation sequence.
3. `SUCCESS_METRICS.md` — how progress is measured.
4. `RISK_POLICY.md` — safety boundaries and blocker semantics.
5. `docs/plans/alpha_factory_current_slice.md` — active PR/slice state.
6. `docs/plans/2026-05-14-edge-unblocking-implementation-plan.md` — current edge-unblocking implementation plan.

## Current active branch and PR

- Branch: `bot/20260514-forecast-dataset-zero-row-root-cause`
- PR: https://github.com/max-chad/ai-screener/pull/25
- Mode: cumulative advisory-only evidence-chain PR.

Always verify branch/PR before editing:

```bash
git status --short --branch
git log -1 --oneline
gh pr view 25 --json number,state,isDraft,headRefName,mergeStateStatus,url
```

## Working mode

Use large safe TDD slices:

1. targeted reads/searches only;
2. RED tests first;
3. minimal implementation;
4. targeted tests;
5. bounded diff-only review for risk-bearing logic;
6. full `./scripts/audit_gates.sh` before commit/push;
7. update PR #25 with before/after funnel counts.

Prefer one cumulative PR over many small PRs unless a separate live/canary package is explicitly required.

## Hard boundaries

Do not touch or enable:

- live submit/cancel/replace;
- `/exchange` paths;
- signer/private-key flows;
- deploy/live/canary authorization;
- runtime policy that can consume capital;
- secrets.

If a task requires any of those, stop and create a separate explicit plan/PR boundary.

## Current baseline to keep in mind

Latest reviewed observe cycle: `1778790036`.

- scanned/proposed/rejected: `1109 / 1109 / 1109`
- cross-venue candidate pairs: `2184`
- exact pairs: `0`
- probability available: `0`
- fee provenance: fallback fee on all cross-venue rows
- quote freshness: not ready
- fill-qualified replay rows: `0`
- positive after-cost EV: `0`

Do not claim monetization until these structural zeroes are repaired with auditable evidence.

## Next recommended slice

Start with Phase 0 + Phase 1.1 from `ROADMAP.md` / edge-unblocking plan:

- add `edge_funnel` to `scripts/analyze_money_readiness_snapshot.py`;
- add overcaution audit counters;
- add non-exact reason samples/leaderboard;
- keep all new fields advisory-only / not-for-runtime-policy;
- run targeted snapshot and cross-venue tests;
- run bounded review focused on false-positive and false-negative edge risk.

## Review prompt pattern

For risk-bearing diffs, give the reviewer only the current diff first and ask:

- Does this create any path for fake edge to look actionable?
- Does this accidentally weaken exactness/probability/fee/freshness/replay gates?
- Does this over-block by hiding useful counterfactual diagnostics?
- Are secrets or raw payloads exposed in samples?
- Is every new field advisory-only / not-for-runtime-policy?

## Final report format

Report concisely:

- PR URL;
- branch;
- commit SHA/subject;
- checks;
- review result and token subtotal if measured;
- safety statement;
- before/after funnel counts;
- next blocker.

## Philosophy

Honest zeroes are useful. Fake positives are dangerous. The agent should make the system better at distinguishing real edge from artifact noise while also detecting when the system is overcautious and suppressing learnable paper-only evidence.
