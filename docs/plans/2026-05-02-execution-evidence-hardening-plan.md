# Execution evidence hardening plan

Date: 2026-05-02
Source review: `docs/reviews/2026-05-02-polymarket-deep-research-audit.md`

## Goal

Convert the external Polymarket audit into one stacked implementation PR with separate commits for docs, costed shadow evidence, data-mode gating, token/outcome-level scaffolding, and keyset discovery support.

The PR must preserve the current fail-closed observe-only posture. None of these changes may enable live trading, weaken canary gates, change allowlists, submit orders, or reinterpret advisory diagnostics as runtime policy.

## Central diagnosis

The current system is useful for observe/research, but it does not yet prove executable Polymarket alpha. The audit identifies four immediate evidence/data-model blockers:

1. Shadow PnL records too-soft entries at `reference_price` with no fees, spread/slippage reserve, or fillability signal.
2. Wide `book_only` collection can make trades/market-info dependent alpha families look meaningful when their required inputs are absent.
3. The market representation is biased toward a single primary token instead of explicit YES/NO outcome rows.
4. Broad discovery still needs keyset pagination support to reduce offset-paging drift risk.

## Non-goals

- No live/canary enablement.
- No order submission, cancel/replace behavior, or signer/auth changes.
- No full websocket runtime in this PR.
- No large `run_cycle.py` architectural split in this PR.
- No claims of profitability from the new metrics until post-deploy observe artifacts support them.

## Thesis coverage matrix

- P0-1 soft shadow economics → add fill/cost-adjusted shadow entry fields and tests that fees/spread/slippage/fillability are represented separately from legacy gross/reference markout.
- P0-2 observe-only maturity risk → keep explicit docs and advisory-only labels; do not feed new metrics into live policy in this PR.
- P0-3 `book_only` feature degradation → add family/data-mode gating metadata so affected families are disabled or explicitly degraded under book-only inputs.
- P0-4 primary-token shortcut → add token/outcome-level feature row scaffolding that preserves market id, condition id, token id, outcome name, side, book, and price context.
- P1-1 offset pagination risk → add keyset endpoint client methods and ingestion iterator support with tests; keep fallback compatibility.
- P1-2 threshold-only heuristics → leave strategy threshold redesign for a later replay/research PR after costed evidence exists.
- P1-3 mixed-horizon feedback → defer to follow-up; avoid expanding feedback usage in this PR.
- P1-4 penny-price spread bias → defer detailed normalization until token/outcome rows and costed replay fields are available.

## Commit plan

1. Preserve external audit and this implementation plan.
2. Add execution-aware shadow observation fields and helpers with tests.
3. Add data-mode requirements/degradation gating for alpha families with tests and artifact summary fields.
4. Add token/outcome-level row model scaffolding with tests.
5. Add Polymarket keyset pagination client/ingestion support with tests.
6. Run full repo gates, independent review, and open one draft PR.

## Validation commands

Use the OpenClaw registered gates for `ai-screener`:

```bash
./scripts/lint.sh
./scripts/test.sh
./scripts/build.sh
git diff --check
```

Targeted tests should be run after each implementation commit before the full gate.

## Runtime safety checklist

- `execution_mode` remains paper/observe in observe service config.
- New fields are diagnostics/evidence only.
- `live_submit_attempts_in_cycle`, `executions_submitted`, and `live_allowed` semantics are unchanged.
- No credential/env files are added to the repo.
- No changes to private-key handling or order signing.
