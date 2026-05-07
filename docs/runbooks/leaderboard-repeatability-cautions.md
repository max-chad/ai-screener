# Leaderboard repeatability cautions

Scope: operator-facing note for Polymarket leaderboard-derived diagnostics. This is advisory-only evidence hygiene, not runtime policy, not a trading authorization, and not a submit-path dependency.

## Leaderboard PnL is taxonomy, not proof

A profitable-looking leaderboard/profile segment should be treated as a hypothesis about behavior type, not proof that a repeatable strategy exists. The current report labels help distinguish:

- `high_conviction_sparse`: a small number of high-edge observations. Treat as a concentrated anecdote until independent cycles/days/markets repeat.
- `systematic_volume`: enough fill-qualified observations to look systematic. Still requires repeatability, EV, and safety review before any promotion discussion.
- `cross_category_broad`: behavior spans categories. Useful for taxonomy, but it can hide a noisy “middle” strategy unless category-level evidence is stable.
- `uncategorized_insufficient_evidence`: do not infer a strategy type yet.

Generated report caution notes such as `leaderboard_pnl_is_taxonomy_not_proof`, `positive_result_is_sparse_high_conviction_anecdote`, and `positive_result_dominated_by_single_category` are deliberately advisory-only and must not unblock readiness gates.

## Verified caveats from the leaderboard analysis

- The article/profile is useful for hypothesis generation, but exact numbers were partially inconsistent.
- Kiyotaka methodology is opaque: category-level positions and selection rules are not independently reproducible from the article alone.
- Polymarket profile PnL / `marketsTraded` may not equal Kiyotaka category trading PnL / positions.
- A single market, day, or category can dominate apparent edge; treat this as concentration risk, not repeatability.

## Operator checklist

Before interpreting a positive scorecard as actionable evidence, confirm:

1. Phase 3 governance still says advisory-only / not-for-runtime-policy.
2. Category repeatability blockers are clear across trusted Polymarket tag/metadata provenance, not title-derived categories.
3. Taxonomy labels are used only for review prioritization and explanation.
4. Sparse or dominated positives remain watch/review items until repeatability and EV evidence pass independently.
5. No live execution, allowlist, submit path, or threshold behavior depends on leaderboard taxonomy fields.
