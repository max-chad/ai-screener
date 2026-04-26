# 2026-04-26 external review remediation plan

## Goal
Convert the uploaded strong-model review into concrete, auditable fixes without weakening the current observe-only safety posture. Treat the review findings as authoritative and prioritize fail-closed P0/P1 remediation before any live capital.

## Source material
- Near-verbatim review extract: `docs/reviews/2026-04-26-external-strong-model-review-extract.md`
- User instruction: treat the review as ground truth and start fixing described problems.

## Central diagnosis
The system is a research/observe screener, not a production money printer. The most promising edge is structural/semantic cross-market arbitrage, but execution, fee/fill modeling, market-data freshness, order lifecycle, inventory/PnL state, and V2 CLOB compatibility are not live-ready.

## Preserve / do not break
- Safe defaults: live disabled, paper mode, dry-run, kill-switch, force-block.
- Existing live-ineligible block for batch REST microstructure families.
- Observe-only ledgers/artifacts and enriched case logging.
- Current PR/main validation gates.

## Thesis coverage matrix
| Review thesis | Remediation response | Priority | Status |
|---|---|---:|---|
| Upstream live request omits `limit_price` while submitter requires it | Add deterministic limit-price selection from executable bid/ask metadata; fail closed when no executable price is available; assert payload includes `limit_price` | P0 | In this slice |
| Legacy/V2 CLOB drift and old fee assumptions | Add V2 aliases (`mts`, `mos`, `fd`, `feeSchedule`) and fail-safe fee extraction; document/guard remaining SDK migration risk | P0 | In this slice + follow-up |
| Flat fallback fee can fake positive EV | Avoid treating missing fee metadata as cheap by default; surface missing/high fee source in EV/shadow; keep live fail-closed if fee cannot be grounded | P0/P1 | In this slice where local code permits |
| Batch REST microstructure is stale alpha | Keep live-ineligible family block; add source receive timestamp plumbing and live freshness should use book receive time over Gamma updated_at | P1 | In this slice if feasible |
| GTC without lifecycle/cancel/replace is unsafe | Keep lifecycle-readiness guard required for real submit; do not enable live; follow-up persistent supervisor | P1 | Guarded, follow-up |
| Risk layer lacks real positions/PnL | Do not claim live readiness; follow-up persistent order/position/PnL ledger | P1 | Follow-up |
| Shadow PnL is optimistic | Cost-adjust entry using bid/ask/spread/fee fields and block non-executable low-quality rows; preserve raw reference separately | P1 | In this slice |
| Low-price bps artifacts | Add price floor / absolute probability edge filter for executable/live/shadow gates | P1 | In this slice if feasible |
| Structural edge is monitor-only | Keep monitor-only until multi-leg executor + lifecycle + inventory are ready | P1 | Follow-up |

## Immediate execution order
1. Tests first: reproduce `limit_price_required` via run-cycle/execute path and V2 fee alias extraction.
2. Implement minimal P0 fixes: limit-price pipeline, V2 constraint/fee aliases, safe fee semantics.
3. Add cost-adjusted shadow entries and/or low-price artifact blocks where tests can pin behavior.
4. Run targeted tests, full repo checks, static scan.
5. Commit and open/update draft PR.

## Blocker criteria before live/canary
- Any live path without `limit_price`.
- Missing/unknown fee metadata treated as low cost.
- Freshness based on Gamma market timestamp rather than book/source receive timestamp for live.
- No lifecycle/cancel readiness.
- No persistent order/position/PnL recovery for anything beyond microscopic manual canary.
