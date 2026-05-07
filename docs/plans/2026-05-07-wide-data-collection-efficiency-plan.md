# Wide Data Collection Efficiency Plan

> **For Hermes:** Use subagent-driven-development skill to implement this plan task-by-task.

**Goal:** Increase observe-only Polymarket + Hyperliquid data volume and quality for statistically useful paper/shadow evaluation without enabling live trading.

**Architecture:** Keep execution fail-closed (`paper`, `dry_run`, `force_block`, kill switch). Replace expensive per-token polling with batch/streaming-first collection, add adaptive pacing/retry and better freshness telemetry, and persist append-only samples so statistical power grows across cycles.

**Tech Stack:** Python observe pipeline in `src/run_cycle.py`, venue clients/ingestors under `src/clients/` and `src/ingest/`, artifacts under `src/reporting/` and `src/signals/`, Hermes cron wrapper `~/.hermes/scripts/ai_screener_observe_only.sh`.

---

## Documentation Review

### Polymarket

Official sources checked:
- API overview: https://docs.polymarket.com/api-reference/introduction
- Rate limits: https://docs.polymarket.com/api-reference/rate-limits
- Gamma OpenAPI: https://docs.polymarket.com/api-spec/gamma-openapi.yaml
- CLOB OpenAPI: https://docs.polymarket.com/api-spec/clob-openapi.yaml
- Data OpenAPI: https://docs.polymarket.com/api-spec/data-openapi.yaml
- Market WebSocket: https://docs.polymarket.com/market-data/websocket/market-channel

Verified collection implications:
- Use Gamma keyset pagination for discovery:
  - `GET /markets/keyset`, max `limit=1000`.
  - `GET /events/keyset`, max `limit=500`.
  - `after_cursor=<next_cursor>` for continuation.
  - Good filters: `closed=false`, `active=true`, `order=updatedAt`, `ascending=false`, liquidity/volume/end-date windows.
- Gamma fields `clobTokenIds`, `outcomes`, `outcomePrices` are JSON-encoded strings and must be parsed defensively.
- CLOB has POST batch endpoints and these should be preferred over single-token loops:
  - `POST /books`
  - `POST /prices`
  - `POST /midpoints`
  - `POST /spreads`
  - `POST /last-trades-prices`
- Use full `/books` only for candidate markets that need executable depth/slippage; use `/midpoints`, `/prices`, `/spreads`, and `/last-trades-prices` for broad cheap screening.
- Useful official rate limits:
  - Gamma `/markets`: 300 requests / 10s; list markets/events: 900 / 10s.
  - CLOB `/book`, `/price`, `/midpoint`: 1500 / 10s each.
  - CLOB `/books`, `/prices`, `/midpoints`: 500 / 10s each.
  - Data `/trades`: 200 / 10s.
- WebSocket market channel can stream `book`, `price_change`, `last_trade_price`, `tick_size_change`, plus optional `best_bid_ask`, `new_market`, `market_resolved`. Recommended pattern is REST bootstrap + WS incremental + periodic REST reconciliation.

### Hyperliquid

Official sources checked:
- Info endpoint: https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint.md
- Spot/outcome metadata: https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/spot.md
- Asset IDs: https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/asset-ids.md
- HIP-4 outcome markets: https://hyperliquid.gitbook.io/hyperliquid-docs/hyperliquid-improvement-proposals-hips/hip-4-outcome-markets.md
- Rate limits: https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/rate-limits-and-user-limits.md
- WebSocket: https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket.md
- Subscriptions: https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/subscriptions.md

Verified collection implications:
- Public reads use `POST https://api.hyperliquid.xyz/info`.
- `outcomeMeta` currently works on mainnet even though docs describe it as testnet-only.
- Live `outcomeMeta` shape uses `outcome` as the id field:
  - example fields: `outcome`, `name`, `description`, `sideSpecs`.
- Outcome description is machine-readable:
  - `class:priceBinary|underlying:BTC|expiry:YYYYMMDD-HHMM|targetPrice:<price>|period:<period>`.
- Official asset notation for HIP-4 outcome side books is:
  - `encoding = 10 * outcome + side`
  - side `0/1`
  - spot coin: `#<encoding>`
  - token name: `+<encoding>`
  - asset id: `100000000 + encoding`
- Important correction: `@{outcome_id}` may return data, but docs define `@index` as spot-pair notation, not outcome-side notation. The collector must use `#<10*outcome+side>` for outcome l2Book/BBO/trades/candles.
- Efficient endpoints/subscriptions:
  - `allMids` is cheap REST aggregate, weight 2, and WS subscription exists.
  - `l2Book` is REST/WS per coin, weight 2; returns up to 20 levels per side.
  - `bbo` WS is cheaper if only top of book is needed.
  - `trades` WS is better for tick collection; REST `recentTrades` is only short gap repair.
  - `candleSnapshot` is useful for bootstrap/backfill, max recent 5000 candles, but expensive for broad polling.
- Rate limits:
  - REST aggregate weight limit: 1200/min/IP.
  - WS: max 10 connections, 30 new connections/min, 1000 subscriptions, 2000 outbound messages/min.
  - Server closes if it has not sent data for 60s; send ping / reconnect / resubscribe.

---

## Current Runtime Bottlenecks

Observed from wide cycle `1778133092`:
- Polymarket:
  - `market_limit=500`
  - `discovery_limit=120000`
  - `book_probe_limit=500`
  - `discovery_candidate_rows_seen=13996`
  - `discovery_usable_bundle_total=353`
  - `book_probe_budget_exhausted=true`
  - `endpoint_error:get_book=272`
- Hyperliquid:
  - `outcomes_seen=1`
  - `rows=2`
  - `valid_books=2`
  - `degraded=false`
- Cross-venue:
  - `cross_venue_outcome_arbitrage_row_count=1412`
  - `cross_venue_ev_row_count=1412`
  - no actionable pairs yet.
- Safety:
  - `execution_mode=paper`
  - `executor_dry_run=true`
  - live submits `0`.

Main bottlenecks:
1. Polymarket book probing is expensive and error-prone; raising only `book_probe_limit` will likely increase errors without proportional samples.
2. The collector uses too much full-book probing for broad discovery instead of cheap batch quote screening first.
3. Hyperliquid source currently has only one active outcome; statistical power must grow append-only over time and through WS/candle/trade streams.
4. Cross-venue freshness/equivalence telemetry is not good enough to separate semantic matching coverage from stale quote blocking.
5. Hyperliquid coin notation must be corrected from the interim `@{outcome}` shape to official/current outcome-side `#<10*outcome+side>`.

---

## Implementation Tasks

### Task 1: Correct Hyperliquid outcome-side coin notation

**Objective:** Ensure Hyperliquid l2Book/BBO/trades/candle collection targets outcome sides, not unrelated spot-pair indices.

**Files:**
- Modify: `src/venues/models.py`
- Modify: `src/ingest/hyperliquid_outcome_ingestor.py`
- Test: `tests/venues/test_hyperliquid_outcome_parser.py`
- Test: `tests/ingest/test_hyperliquid_outcome_ingestor.py`

**Steps:**
1. Add/adjust helper that derives `book_coin="#<10*outcome+side>"` while preserving existing `venue_token_id="+<encoding>"` and `asset_id=str(100000000 + encoding)`.
2. Write RED test proving outcome id `4`, side `0/1` calls l2Book with `#40` and `#41`, not `@4` or `100000040`.
3. Implement minimal code path.
4. Run:
   - `PYTHONPATH=. pytest -q tests/ingest/test_hyperliquid_outcome_ingestor.py tests/venues/test_hyperliquid_outcome_parser.py`
5. Run a read-only live smoke that only checks `outcomeMeta` + `l2Book` on derived `#` coins.

### Task 2: Add Polymarket batch quote screening stage

**Objective:** Increase Polymarket coverage by using cheap batch CLOB endpoints before expensive full-book probes.

**Files:**
- Modify: `src/clients/polymarket_client.py`
- Modify: `src/ingest/polymarket_ingestor.py`
- Test: `tests/ingest/test_polymarket_ingestor.py`
- Test: `tests/clients/test_polymarket_client.py` if present; otherwise create focused client tests.

**Steps:**
1. Add client methods for POST batch endpoints:
   - `/midpoints`
   - `/prices`
   - `/spreads`
   - optionally `/last-trades-prices`
   - `/books` later, chunked.
2. Add chunking with conservative default chunk size, e.g. 100 tokens, configurable via env.
3. Add tests for JSON body shape, response normalization, partial failure handling, and split-on-error fallback.
4. In wide ingest, first collect cheap quote features for candidate tokens, then select only promising/liquid/fresh candidates for full `/book`.
5. Keep full book as executable-depth evidence only; cheap quotes are advisory/pre-filter evidence.

### Task 3: Add adaptive Polymarket book-probe pacing/retry

**Objective:** Reduce `endpoint_error:get_book` and make higher probe budgets useful.

**Files:**
- Modify: `src/ingest/polymarket_ingestor.py`
- Possibly modify: `src/clients/polymarket_client.py`
- Modify: `deploy/scripts/observe-only-cycle.sh`
- Modify: `~/.hermes/scripts/ai_screener_observe_only.sh` during deploy, not necessarily committed.
- Test: `tests/ingest/test_polymarket_ingestor.py`
- Test: `tests/deploy/test_observe_only_systemd.py`

**Steps:**
1. Add env knobs:
   - `AI_SCREENER_OBSERVE_BOOK_PROBE_SLEEP_MS`
   - `AI_SCREENER_OBSERVE_BOOK_PROBE_MAX_ATTEMPTS`
   - `AI_SCREENER_OBSERVE_BOOK_PROBE_BACKOFF_MS`
   - `AI_SCREENER_OBSERVE_BOOK_PROBE_CHUNK_SIZE`
   - `AI_SCREENER_OBSERVE_BOOK_PROBE_ERROR_RATE_SLOWDOWN_THRESHOLD`
2. Add retry only for transient/network/429/5xx-like failures; fail closed on malformed/one-sided/crossed books.
3. Add adaptive slowdown if endpoint error rate rises.
4. Add telemetry:
   - `book_probe_success_count`
   - `book_probe_endpoint_error_count`
   - `book_probe_no_usable_book_count`
   - `book_probe_success_rate`
   - `book_probe_error_rate`
5. Validate that probe budget is not silently consumed by retries in a misleading way; count both attempts and candidate probes separately.

### Task 4: Persist discovery and probe manifests

**Objective:** Avoid redoing Gamma discovery every cycle and allow follow-up probing of unprobed candidates.

**Files:**
- Modify: `src/ingest/polymarket_ingestor.py`
- Modify: `src/run_cycle.py`
- Create/modify reporting artifact tests under `tests/reporting/` or `tests/test_run_cycle.py`.

**Steps:**
1. Emit a discovered-candidate manifest artifact with stable identifiers:
   - `conditionId`
   - token ids
   - market/event ids
   - liquidity/volume/updatedAt/endDate
   - prefilter reason / priority score
2. Emit a probe manifest:
   - probed token ids
   - skipped due to budget
   - endpoint failures
   - no usable book
3. On next cycle, prioritize:
   - fresh/updated markets
   - previously unprobed high-priority markets
   - markets with prior good data needing refresh.
4. Add tests proving stale manifests do not authorize runtime decisions.

### Task 5: Improve Gamma discovery strategy

**Objective:** Increase and stabilize the candidate universe without blindly raising limits.

**Files:**
- Modify: `src/ingest/polymarket_ingestor.py`
- Tests: `tests/ingest/test_polymarket_ingestor.py`

**Steps:**
1. Use `/markets/keyset` as canonical broad discovery with `limit=1000` and `closed=false`, `active=true`, ordered by `updatedAt desc`.
2. Add optional `/events/keyset` pass for event-level discovery, deduped by `conditionId`/token id.
3. Track stop reasons:
   - cursor exhausted
   - duplicate cursor
   - discovery limit reached
   - API error
   - no new markets after overlap window.
4. Add overlap window for incremental refresh.
5. Add periodic full reconciliation mode, e.g. once per day.

### Task 6: Add Hyperliquid append-only sample storage

**Objective:** Make Hyperliquid statistically useful despite few active outcomes per cycle.

**Files:**
- Modify: `src/ingest/hyperliquid_outcome_ingestor.py`
- Modify: `src/run_cycle.py`
- Possibly modify: `src/clients/hyperliquid_client.py`
- Test: `tests/ingest/test_hyperliquid_outcome_ingestor.py`
- Test: `tests/test_run_cycle.py`

**Steps:**
1. Append each outcome-side snapshot to a JSONL store keyed by outcome id, side, and timestamp.
2. Track unique outcomes over time.
3. Add optional REST `allMids` reference-only snapshot artifact, explicitly `not_executable_evidence`.
4. Add candle/trade backfill only if docs-supported and bounded by rate limits.
5. Keep l2Book/BBO/trades/candles separate by evidence tier.

### Task 7: Introduce WebSocket collectors as a separate observe-only component

**Objective:** Move high-frequency data quantity from polling to streaming.

**Files:**
- Create: `src/collectors/polymarket_ws_collector.py`
- Create: `src/collectors/hyperliquid_ws_collector.py`
- Create: `deploy/scripts/observe-ws-collector.sh`
- Tests: new unit tests with fake WS messages and reconnect cases.

**Steps:**
1. Polymarket WS:
   - REST bootstrap token universe.
   - Subscribe to market channel shards.
   - Store `book`, `price_change`, `last_trade_price`, `best_bid_ask` events.
   - Ping every 10s.
   - Periodic REST reconciliation.
2. Hyperliquid WS:
   - Subscribe to `allMids` and per-outcome `bbo` initially.
   - Add `l2Book`/`trades`/`candle` only for selected active outcomes.
   - Ping/reconnect/resubscribe within documented WS limits.
3. Write append-only raw event JSONL plus normalized rollup artifacts.
4. Add script-only cron/systemd watchdog that stays silent unless collector dies or backlog grows.

### Task 8: Fix cross-venue freshness/equivalence diagnostics

**Objective:** Turn large cross-venue artifacts into useful diagnostics instead of generic `stale_quote` noise.

**Files:**
- Modify: `src/signals/cross_venue_outcome_arbitrage.py`
- Modify: `src/venues/polymarket_adapter.py`
- Modify: `src/reporting/venue_artifacts.py`
- Modify: `src/run_cycle.py`
- Tests: `tests/signals/test_cross_venue_outcome_arbitrage.py`, `tests/test_run_cycle.py`

**Steps:**
1. Ensure Polymarket normalized books have correct `snapshot_ts_ms` from book timestamp or collection time fallback.
2. Split stale reasons:
   - `missing_polymarket_snapshot_ts`
   - `stale_polymarket_quote`
   - `stale_hyperliquid_quote`
   - `missing_hyperliquid_snapshot_ts`
3. Compute semantic equivalence counts independently from quote freshness blocking.
4. Make observe-only max quote age configurable without changing runtime promotion policy.
5. Store full counts but sample blocked rows if artifact size explodes.

### Task 9: Deploy cautiously and measure collection yield

**Objective:** Change runtime collection in controlled observe-only steps.

**Files:**
- Modify: `~/.hermes/scripts/ai_screener_observe_only.sh`
- Possibly modify: Hermes cron job config.

**Steps:**
1. Keep live safeguards unchanged.
2. Rollout knobs in stages:
   - Stage A: batch quote screening + current `book_probe_limit=500`.
   - Stage B: raise `book_probe_limit=1000` if endpoint error rate improves.
   - Stage C: raise market target only after success rate is stable.
3. Compare before/after metrics per cycle:
   - usable bundles
   - endpoint errors
   - probe success rate
   - shadow rows
   - Hyperliquid unique outcome-side snapshots
   - cross-venue exact/equivalence counts
   - artifact sizes
4. Keep archives separated by rollout version.

---

## Validation Commands

Run after each implementation slice:

```bash
PYTHONPATH=. pytest -q tests/ingest/test_hyperliquid_outcome_ingestor.py tests/venues/test_hyperliquid_outcome_parser.py
PYTHONPATH=. pytest -q tests/ingest/test_polymarket_ingestor.py
PYTHONPATH=. pytest -q tests/signals/test_cross_venue_outcome_arbitrage.py tests/test_run_cycle.py
./scripts/lint.sh
./scripts/test.sh
./scripts/build.sh
git diff --check
```

For observe deployment smoke:

```bash
~/.hermes/scripts/ai_screener_observe_only.sh
PYTHONPATH=. python -m src.reporting.cycle_artifacts data/observe/artifacts --latest-n 1
PYTHONPATH=. python -m src.reporting.shadow_execution_replay_rollup data/observe/artifacts --latest-n 1
```

Safety assertions after every run:
- `execution_mode=paper`
- `executor_dry_run=true`
- `executor_force_block=true`
- `kill_switch=true`
- `enable_live=false`
- `live_submit_attempts_in_cycle=0`
- `executions_submitted=0`

---

## Premortem

**Frame:** 6 months from now this plan failed. We are identifying why before execution.

**Most likely failure:** We raise limits and add more polling, but do not reduce expensive `/book` error rate. The pipeline produces more endpoint failures and bigger artifacts, not more valid statistical samples.

**Most dangerous failure:** A cheap quote or aggregate midpoint accidentally gets treated as executable evidence. That creates false alpha and can later contaminate live-readiness decisions.

**Hidden assumption:** More rows automatically mean better statistics. In reality, stale quotes, duplicate markets, missing probability evidence, and non-executable aggregate mids can make the sample larger but less trustworthy.

**Plan changes from premortem:**
- Add batch quote screening before full book probing instead of simply raising `book_probe_limit`.
- Label every data tier explicitly: discovery-only, quote-only, book-executable, reference-only, not-for-runtime-policy.
- Correct Hyperliquid `#<encoding>` outcome notation before relying on current Hyperliquid samples.
- Add freshness/equivalence telemetry before optimizing cross-venue opportunities.
- Roll out knobs in measured stages with archives separated by rollout version.

**Pre-execution checklist:**
- [ ] Hyperliquid live smoke confirms `#<10*outcome+side>` books for current `outcomeMeta`.
- [ ] Polymarket batch endpoints are covered by tests and fail closed on partial errors.
- [ ] Full observe safety assertions still pass.
- [ ] A before/after yield report is defined before changing cron limits.
- [ ] No aggregate/reference-only data path can authorize runtime/live policy.

---

## Recommended Execution Order

1. Task 1: Hyperliquid `#<encoding>` correction. This is correctness-critical.
2. Task 2: Polymarket batch quote screening.
3. Task 3: adaptive Polymarket pacing/retry.
4. Task 8: cross-venue freshness diagnostics.
5. Task 4/5: discovery/probe manifests and incremental Gamma strategy.
6. Task 6: Hyperliquid append-only samples.
7. Task 7: WebSocket collectors as a separate component.
8. Task 9: staged deployment/yield measurement.

Do not jump directly to WebSockets or much higher limits before Tasks 1–3 are green; otherwise the system will collect a lot of data whose evidence tier and freshness are still ambiguous.
