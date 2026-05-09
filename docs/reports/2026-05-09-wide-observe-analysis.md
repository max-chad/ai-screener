# Wide observe analysis — PR #23 sample

Generated: 2026-05-09T12:02:44Z

Scope: one explicit observe-only sample run from the current PR branch, using `market_limit=50`, `discovery_limit=500`, `book_probe_limit=50`, and storage under `/tmp/ai-screener-pr23-observe`. This is a small triage sample, not profitability evidence.

## Safety invariants

Wrapper preflight passed immediately before the run with `enable_live=false`, `execution_mode=paper`, `executor_dry_run=true`, `executor_force_block=true`, and `kill_switch=true`. The emitted cycle artifact also shows:
- execution_mode: `paper`
- executor_dry_run: `True`
- live_allowed: `0`
- live_submit_attempts_in_cycle: `0`
- executions_submitted: `0`
- executions_dry_run: `0`
- executions_force_blocked: `0`
- guard_tripped: `True`
- monetization_live_readiness_blockers: `['execution_mode_not_live_canary', 'enable_live_false', 'kill_switch_enabled', 'executor_dry_run', 'executor_force_block', 'resting_order_lifecycle_not_ready']`
- live_block_reason_counts: `{'kill_switch_enabled': 32, 'live_trading_disabled': 32, 'order_notional_too_large': 32}`

Conclusion: no live/canary submit path was authorized or exercised.

## Topline
- cycle_id: `1778328065`
- proposed: `34`
- promoted: `32`
- monitored: `2`
- rejected: `0`
- discovery_candidate_rows_seen: `500`
- discovery_book_probe_attempts: `50`
- discovery_usable_bundle_total: `50`
- ev_counterfactual_ev_positive_candidates: `0`
- shadow_pnl_observation_count: `34`
- cross_venue_ev_available_count: `0`
- cross_venue_ev_rows: `0`
- cross_venue artifact rows: `0`
- cross_venue arbitrage rows: `0`
- cross_venue equivalence rows: `0`

## Why `cross_venue_ev_available_count == 0`

Primary explanation in this sample: no cross-venue candidate rows were produced before EV evaluation.

- `observe_sample_quality_cross_venue_ev_rows`: `0`
- `observe_sample_quality_hyperliquid_rows`: `0`
- `venue_counts`: `{'polymarket': 100}`
- `executable_evidence_counts`: `{'polymarket': 100}`
- cross-venue EV `blocked_reason_counts`: `{}`
- observe sample blocker counts: `{'cross_venue_ev_missing': 1, 'hyperliquid_degraded_or_missing': 1, 'polymarket_quote_book_bundle_stale_quote_book_timestamp': 1, 'polymarket_quote_book_stale_quote_book_timestamp': 1, 'quote_book_freshness_not_ready': 1}`
- observe profitability calibration blockers: `{'cross_venue_ev_missing': 1, 'hyperliquid_degraded_or_missing': 1, 'insufficient_cross_venue_ev_rows': 1, 'insufficient_polymarket_usable_bundles': 1, 'insufficient_shadow_replay_rows': 1, 'polymarket_quote_book_bundle_stale_quote_book_timestamp': 1, 'polymarket_quote_book_stale_quote_book_timestamp': 1, 'quote_book_freshness_not_ready': 1}`

Interpretation: this was a Polymarket-only usable-book sample (`venue_counts={polymarket: 100}`) with `hyperliquid_rows=0`, so there were no exact-equivalence cross-venue rows to classify into non-exact equivalence, stale/missing quote, Hyperliquid probability, or true no-edge buckets. The top current blocker is therefore data coverage / Hyperliquid-side absence, not a demonstrated no-edge result.

## Existing evidence still useful from this sample

- Polymarket usable bundles: `50` / budget `50`
- Polymarket usable bundle rate: `1.0`
- Quote freshness issue counts: `{'stale_quote_book_timestamp': 1}`
- Endpoint errors: `{}`
- Shadow execution replay rows: `34`
- Shadow execution replay status counts: `{'blocked': 2, 'full': 32}`
- Shadow execution replay reason counts: `{'invalid_action': 2}`

## Readiness / profitability claims

Do not claim profitability or readiness from this sample:

- observe sample quality status: `observe_sample_quality_blocked_or_insufficient`
- profitability calibration status: `calibration_sample_blocked_or_insufficient`
- profitability calibration blockers include insufficient cross-venue EV rows, insufficient Polymarket usable bundles versus production threshold, insufficient shadow replay rows, Hyperliquid degraded/missing, and quote-book freshness blockers.

## Next fixes

1. Keep PR #23 missing-economics blockers: incomplete cost/capacity/adverse-selection evidence must stay EV-unavailable.
2. For the next observe run, restore/verify Hyperliquid-side collection so `hyperliquid_rows > 0`; otherwise cross-venue EV cannot diagnose equivalence or edge quality.
3. Once cross-venue rows exist, split `cross_venue_ev_available_count == 0` into row-level buckets: non-exact equivalence, stale/missing quotes, missing Hyperliquid probability inputs, Polymarket one-sided/low-quality books, missing economics, and true no-edge.
4. Keep all outputs advisory-only / not-for-runtime-policy until strict replay and profitability calibration thresholds pass.
