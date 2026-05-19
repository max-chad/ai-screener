# Weather / Official-Source Event-Driven Proof Plan

> **For Hermes:** This is a new bounded research hypothesis, not continuation of the closed `ai-screener` alpha. Implement with strict TDD, no live trading, no order submission, no funding/runtime changes, and subagent-driven-development if execution is approved.

**Goal:** Prove or falsify whether pre-mapped weather/official-source event markets can produce repeatable positive after-cost edge using point-in-time source updates and executable order-book snapshots.

**Architecture:** Use the closed `ai-screener` repository as a research base and guardrail library. Build an offline/paper-only proof harness: market discovery and source mapping in the slow path; deterministic source update detection, fair-value update, executable book check, and simulated fill in the proof path. LLMs may help parse rules and flag ambiguity, but must not be in any latency-critical or execution-critical path.

**Tech Stack:** Python, pytest, SQLite or DuckDB, JSONL/Parquet artifacts, Kalshi/Polymarket read-only market APIs, NWS API, NOAA/NCEI/GHCNd historical weather data, existing ai-screener artifact/readiness/LCB patterns.

---

## Executive decision

**Verdict:** `BUILD_PROOF`

**Confidence:** medium

**Scope:** 10-14 calendar days, offline/paper-only. No live trading, no submit/cancel/approve/transfer path, no runtime policy relaxation, no Rust/Go rewrite, no paid feeds until the free-source proof shows at least weak signal.

**First hypothesis:** Weather threshold markets sometimes lag official weather forecasts/observations enough to create small executable after-cost EV when markets are pre-mapped to official sources and thresholds.

**Reason to try:** Weather has recurring markets, clean-ish resolution, public official data, repeated events, non-millisecond latency windows, and less legal/ethical rot than sports insider feeds, war/death markets, or ultra-short crypto.

**Reason to stay bounded:** There is no proven edge yet. The old project already proved that nice infrastructure without positive after-cost LCB is a treadmill.

---

## Non-negotiable boundaries

- No live trades.
- No paper/live/funding/runtime authorization.
- No submit/order/cancel/replace/approve/transfer implementation.
- No funded credentials in runtime.
- No Polymarket CLOB V2 execution migration in this proof.
- No market-making bot.
- No generic AI news agent.
- No LLM in the hot path.
- No paid-feed integration before free-source proof produces measurable signal.
- No tuning thresholds after seeing PnL unless split by train/validation/test and documented.
- No ambiguous settlement markets in the pass set.

All artifacts must state `advisory_only=true`, `not_for_runtime_policy=true`, `paper_execution_authorized=false`, and `live_execution_authorized=false`.

---

## Success criteria

The proof passes only if all criteria are met:

1. **Clean mappings**
   - At least 8-12 weather market series/city-threshold mappings inspected.
   - At least 5 mappings accepted as deterministic and source-backed.
   - Every accepted market has explicit station/gridpoint/source, threshold, date/window, settlement rule, market side semantics, and close/settlement timing.

2. **Point-in-time data**
   - Source timestamp and fetch timestamp are stored separately.
   - Market book timestamp and fetch timestamp are stored separately.
   - No lookahead data enters features, labels, or replay.
   - Synthetic/test fixtures are clearly separated from real observations.

3. **Sufficient observations**
   - Target: at least 50 usable event/windows.
   - Minimum exception: fewer than 50 only if the report justifies why repeated intraday windows are independent enough; this cannot be used to pass with fewer than 5 executable candidates.

4. **Executable candidate quality**
   - At least 5 usable candidates after all filters.
   - Candidates use executable bid/ask, not midpoint-only, Gamma-only, prose-only, or stale quotes.
   - Fees, spread, slippage, min size, quote age, and top-of-book capacity are included.

5. **Economic result**
   - Positive after-cost EV in replay.
   - Conservative bootstrap/LCB for simulated PnL is not negative.
   - Brier/log-loss improvement over market baseline is present, but does not count without executable after-cost PnL.

6. **Concentration and capacity**
   - No single city, storm, threshold, or market explains the entire result.
   - Capacity supports at least a tiny realistic order size, initially `$25` equivalent as a reporting threshold, not authorization.

7. **Safety**
   - All authorization fields remain false.
   - Repo docs continue to state that the previous alpha is closed.
   - Proof output recommends `KILL`, `RESEARCH_MORE`, or `PROMOTE_TO_PAPER_PROOF_DESIGN`; never any live-ready verdict.

---

## Kill criteria

Kill the hypothesis immediately if any condition is true after the bounded window:

- Fewer than 5 clean source-backed market mappings.
- Fewer than 50 usable windows and no defensible reason for a smaller sample.
- Fewer than 5 executable candidates.
- After-cost EV is non-positive.
- PnL LCB / conservative bootstrap is negative.
- Capacity is below tiny-order reporting threshold.
- Resolution mapping is ambiguous for profitable rows.
- Market moves before the recorded source-update timestamp, implying the proof is slower than the real signal.
- Profits come from one storm/snow/weather outlier.
- Profits require stale quotes or midpoint-only fills.
- The implementation requires live trading, paid feeds, or a rewrite before any signal is visible.

A killed proof is a valid successful research outcome.

---

## Opportunity boundaries and rationale

### Why weather first

Weather is the first proof because it has:

- recurring event structure;
- public official sources;
- concrete thresholds;
- many city/date variants;
- station/gridpoint data;
- potentially minutes-scale reaction windows;
- enough historical data to model basic probabilities;
- lower legal and ethical risk than sports/live insider-like feeds.

### Why not generic news first

Generic news latency fails if the system needs an LLM to read arbitrary news, infer impacted markets, calculate EV, and submit before the market moves. That is fantasy. The viable version is pre-mapped official-source monitoring where the hot path only checks deterministic source updates.

### Why not crypto/sports first

Ultra-short crypto and in-game sports are likely bot/feed dominated. They need low-latency infra, paid feeds, queue-position logic, and legal clarity before they are worth touching. That is not a 1-2 week proof.

---

## Data model

Create narrow schemas before collecting data. Every row should be replayable and auditable.

### `market_mapping`

Fields:

- `mapping_id`
- `platform` (`kalshi`, `polymarket`)
- `market_id` / `ticker`
- `event_title`
- `market_title`
- `city`
- `station_id` nullable
- `gridpoint_id` nullable
- `threshold_value`
- `threshold_unit`
- `threshold_operator` (`>=`, `>`, `<=`, `<`, `between`)
- `weather_metric` (`daily_high`, `daily_low`, `rain_amount`, `snow_amount`)
- `event_date`
- `market_close_time`
- `settlement_source_url`
- `resolution_rule_text_hash`
- `side_yes_meaning`
- `side_no_meaning`
- `mapping_status` (`accepted`, `rejected_ambiguous`, `needs_manual_review`)
- `rejection_reason`
- `advisory_only=true`

### `source_snapshot`

Fields:

- `source_snapshot_id`
- `mapping_id`
- `source_name` (`nws_forecast_hourly`, `nws_observation`, `ghcnd_daily`)
- `source_url`
- `source_timestamp`
- `fetch_timestamp`
- `raw_payload_path`
- `parsed_metric_value`
- `parsed_metric_unit`
- `forecast_issue_time`
- `observation_time`
- `quality_flags`
- `parser_status`

### `book_snapshot`

Fields:

- `book_snapshot_id`
- `mapping_id`
- `platform`
- `market_id` / `ticker`
- `fetch_timestamp`
- `exchange_timestamp` nullable
- `best_yes_bid`
- `best_yes_ask`
- `best_no_bid`
- `best_no_ask`
- `top_of_book_yes_ask_size`
- `top_of_book_no_ask_size`
- `midpoint`
- `spread`
- `min_order_size`
- `tick_size`
- `fee_rate_or_schedule_id`
- `book_status`

### `candidate_replay`

Fields:

- `candidate_id`
- `mapping_id`
- `source_snapshot_id`
- `book_snapshot_id`
- `model_probability_yes`
- `market_probability_yes_executable`
- `side`
- `limit_price`
- `simulated_fill_price`
- `simulated_size`
- `gross_edge`
- `fee_estimate`
- `spread_cost`
- `slippage_estimate`
- `after_cost_ev`
- `capacity_notional`
- `quote_age_seconds`
- `candidate_status`
- `blockers`
- `paper_execution_authorized=false`
- `live_execution_authorized=false`

---

## Architecture

### Slow path

1. **Market discovery**
   - Fetch Kalshi weather series/markets and Polymarket weather markets read-only.
   - Filter by liquidity, clean binary threshold structure, close time, and available rule text.

2. **Market/source mapping**
   - Convert market wording into station/gridpoint/threshold/date/rule records.
   - Use LLM only to propose or flag mappings.
   - Deterministic validators must accept or reject every mapping.

3. **Source collection**
   - Fetch NWS hourly forecasts, station observations, alerts only if relevant, and NOAA/NCEI/GHCNd historical data.
   - Store raw payloads and parsed rows.

4. **Feature generation**
   - Forecast-vs-threshold distance.
   - Time-to-close.
   - Forecast issuance age.
   - Observation trend.
   - Historical station climatology.
   - Market price/book state.

5. **Modeling**
   - Start with simple baselines: market midpoint, logistic model, threshold-distance heuristic, climatology fallback.
   - Avoid deep learning in proof unless simple baselines show signal.

6. **Replay and reporting**
   - Simulate executable fills from bid/ask.
   - Include fee/spread/slippage/min-size/capacity.
   - Emit candidate report, PnL report, LCB report, and kill recommendation.

### Future hot path, explicitly out of scope for first proof

Only if proof passes:

1. Source watcher.
2. Deterministic event detector.
3. Precomputed market lookup.
4. Lightweight probability update.
5. WebSocket/current book read.
6. After-cost EV gate.
7. Risk/capacity gate.
8. Paper-only intent log.
9. Audit artifact.

No LLM in hot path.

---

## Implementation tasks

### Phase 0: Research branch and guardrails

**Objective:** Ensure the new proof cannot be mistaken for the old alpha continuation or trading authorization.

**Files:**

- Create: `docs/plans/2026-05-19-weather-official-source-proof-plan.md`
- Later create: `docs/reports/weather_official_source/README.md`
- Later modify: `README.md` only to link to the proof plan if implementation starts.

**Steps:**

1. Add this plan.
2. Run docs/search check for unsafe authorization phrases in new proof files.
3. Commit plan separately.

**Verification:**

- New plan says current alpha is closed.
- New plan says no live/paper/funding/runtime authorization.

---

### Phase 1: Market mapping fixtures and schema

**Objective:** Define the deterministic mapping schema and tests before touching APIs.

**Files:**

- Create: `src/research/weather_official_source/schema.py`
- Create: `tests/research/test_weather_mapping_schema.py`

**TDD tasks:**

1. Test that an accepted mapping requires platform, market id/ticker, city, metric, threshold, event date, side semantics, and source reference.
2. Test that missing station/gridpoint/source marks mapping as `needs_manual_review` or `rejected_ambiguous`, not accepted.
3. Test that all mapping objects serialize with `advisory_only=true`.
4. Implement dataclasses or Pydantic-like plain validation without adding heavy dependencies unless already present.

**Verification command:**

```bash
pytest tests/research/test_weather_mapping_schema.py -q
```

---

### Phase 2: Read-only market discovery adapters

**Objective:** Collect candidate weather markets without any trading capability.

**Files:**

- Create: `src/research/weather_official_source/kalshi_discovery.py`
- Create: `src/research/weather_official_source/polymarket_discovery.py`
- Create: `tests/research/test_weather_market_discovery.py`

**TDD tasks:**

1. Test parser accepts sample Kalshi weather market payload and extracts ticker, title, close time, category, liquidity hints.
2. Test parser rejects non-weather and ambiguous non-threshold markets.
3. Test parser accepts sample Polymarket weather payload but marks missing station/source as manual-review unless rules provide enough evidence.
4. Implement HTTP fetch behind a `--dry-run` / `--fixture` mode first; live HTTP should be optional and read-only.

**Verification command:**

```bash
pytest tests/research/test_weather_market_discovery.py -q
```

---

### Phase 3: NWS/NOAA source collectors

**Objective:** Store official-source snapshots with source/fetch timestamps separated.

**Files:**

- Create: `src/research/weather_official_source/nws_client.py`
- Create: `src/research/weather_official_source/noaa_history.py`
- Create: `tests/research/test_weather_source_collectors.py`

**TDD tasks:**

1. Test NWS forecast fixture parses forecast issue time, valid time, temperature, unit, and gridpoint.
2. Test NWS observation fixture parses observation time, station, metric, quality flags.
3. Test fetch timestamp is generated locally and never replaces source timestamp.
4. Test malformed/missing timestamps fail closed.
5. Test raw payload path is emitted for audit.

**Verification command:**

```bash
pytest tests/research/test_weather_source_collectors.py -q
```

---

### Phase 4: Book snapshot ingestion

**Objective:** Capture executable market state for replay using existing guardrail style.

**Files:**

- Create: `src/research/weather_official_source/book_snapshot.py`
- Create: `tests/research/test_weather_book_snapshot.py`

**TDD tasks:**

1. Test parser extracts best bid/ask, spread, sizes, min order size, tick size, and fee schedule field when present.
2. Test one-sided, crossed, missing, stale, or midpoint-only books are blocked.
3. Test quote age is computed from fetch/exchange timestamps when available.
4. Test all rows are advisory-only and not runtime policy.

**Verification command:**

```bash
pytest tests/research/test_weather_book_snapshot.py -q
```

---

### Phase 5: Simple probability baselines

**Objective:** Produce fair-value probabilities without overbuilding.

**Files:**

- Create: `src/research/weather_official_source/model.py`
- Create: `tests/research/test_weather_probability_model.py`

**TDD tasks:**

1. Test threshold-distance heuristic probability is monotonic: higher forecast high vs threshold increases YES probability for high-temperature markets.
2. Test climatology fallback emits low-confidence status, not trade-ready status.
3. Test model refuses ambiguous metric/unit mappings.
4. Test market midpoint baseline is recorded separately from model probability.

**Verification command:**

```bash
pytest tests/research/test_weather_probability_model.py -q
```

---

### Phase 6: Executable replay and after-cost EV

**Objective:** Convert model/book/source rows into simulated candidates with conservative costs.

**Files:**

- Create: `src/research/weather_official_source/replay.py`
- Create: `tests/research/test_weather_replay.py`

**TDD tasks:**

1. Test positive model-vs-ask edge becomes a candidate only if bid/ask, fee, min size, capacity, and quote freshness are present.
2. Test midpoint-only edge is blocked.
3. Test fee/spread/slippage reduce EV.
4. Test insufficient top-of-book capacity blocks or caps size.
5. Test candidate rows force paper/live authorization false even if source fixture contains hostile true flags.

**Verification command:**

```bash
pytest tests/research/test_weather_replay.py -q
```

---

### Phase 7: PnL/LCB report and kill recommendation

**Objective:** Emit one operator-facing report that says pass/fail without ambiguity.

**Files:**

- Create: `src/research/weather_official_source/report.py`
- Create: `scripts/analyze_weather_official_source_proof.py`
- Create: `tests/research/test_weather_proof_report.py`

**TDD tasks:**

1. Test fewer than 5 candidates produces `KILL_INSUFFICIENT_CANDIDATES`.
2. Test negative LCB produces `KILL_NEGATIVE_LCB` even if mean is positive.
3. Test concentration failure produces `KILL_CONCENTRATION`.
4. Test all pass conditions produce `PROMOTE_TO_NEXT_PAPER_PROOF_DESIGN`, not live readiness.
5. Test report includes `not_for_runtime_policy=true`.

**Verification command:**

```bash
pytest tests/research/test_weather_proof_report.py -q
```

---

### Phase 8: Bounded live-observe run, still no trading

**Objective:** Run the proof collector for 1-2 weeks in observe-only mode.

**Files:**

- Create: `scripts/run_weather_official_source_observe.py`
- Create: `docs/reports/weather_official_source/runbook.md`
- Create artifacts under: `data/research/weather_official_source/`

**TDD / validation tasks:**

1. Add dry-run fixture mode first.
2. Add rate-limit/backoff and user-agent policies for public APIs.
3. Add lockfile so overlapping collectors do not corrupt artifacts.
4. Add a runbook that says no credentials and no trading.
5. Run one short manual observe cycle and inspect artifacts.

**Verification command:**

```bash
python scripts/run_weather_official_source_observe.py --fixture --out /tmp/weather-proof-fixture
python scripts/analyze_weather_official_source_proof.py --artifacts /tmp/weather-proof-fixture --pretty
```

Expected: report emitted, advisory-only, not enough data yet, no authorization.

---

### Phase 9: Final proof review

**Objective:** Decide kill/research-more/promote based on artifacts, not vibes.

**Files:**

- Create: `docs/reports/weather_official_source/YYYY-MM-DD-proof-review.md`

**Steps:**

1. Count accepted mappings.
2. Count usable windows.
3. Count executable candidates.
4. Compute after-cost EV distribution.
5. Bootstrap/LCB simulated PnL.
6. Check concentration.
7. Check timestamp ordering.
8. Check resolution ambiguity.
9. Issue one verdict:
   - `KILL`
   - `RESEARCH_MORE`
   - `PROMOTE_TO_NEXT_PAPER_PROOF_DESIGN`

**Verification:**

A reviewer can reproduce the verdict from artifacts without reading chat history.

---

## Metrics to report every run

- `accepted_mapping_count`
- `manual_review_mapping_count`
- `rejected_ambiguous_mapping_count`
- `source_snapshot_count`
- `book_snapshot_count`
- `usable_window_count`
- `executable_candidate_count`
- `positive_after_cost_candidate_count`
- `mean_after_cost_ev`
- `median_after_cost_ev`
- `pnl_lcb`
- `capacity_p10_notional`
- `max_city_concentration_pct`
- `max_event_concentration_pct`
- `timestamp_ordering_violation_count`
- `stale_quote_blocked_count`
- `midpoint_only_blocked_count`
- `resolution_ambiguity_blocked_count`
- `verdict`
- `recommended_next_action`

---

## Data quality pitfalls

- NWS observation timestamps can lag fetch time; source time and fetch time must never be conflated.
- Forecast issue time, valid time, and fetch time are three different things.
- Market close time may differ from event/settlement time.
- City names do not uniquely identify stations.
- Airport station observations may not match market wording.
- Threshold units and inclusivity matter (`>` vs `>=`).
- Some markets may resolve from a vendor or exchange-defined source, not the obvious NWS station.
- Weather markets around storms can create outlier-only PnL.
- Thin books can show fake EV that disappears with one tiny fill.
- Market midpoint can be unusable when spread is wide.
- Data collected after close can create lookahead leakage.
- LLM rule parsing can hallucinate station/source mappings; deterministic validators and manual review are mandatory.

---

## Premortem

**Frame:** 6 months from now this weather/official-source proof failed. We are identifying why before execution.

**Most likely failure:** The model beats a naive climatology or midpoint baseline on paper metrics, but executable after-cost replay fails. Spread, fee, stale quotes, and thin capacity eat the apparent edge.

**Most dangerous failure:** A few extreme storm/snow events dominate returns, the report calls the strategy promising, and the next stage overfits into a fragile live system that loses in normal weather regimes.

**Hidden assumption:** Retail weather markets lag official data enough to trade. They may not. Existing weather bettors, local observers, or market makers may already price the source update before our collector sees it.

**Plan changes from premortem:**

- Require executable bid/ask replay, not model-score-only success.
- Require LCB/bootstrap not negative, not just positive mean.
- Require concentration caps by city/event/threshold.
- Require timestamp ordering audit: market movement before source update blocks the candidate.
- Require deterministic source/station mapping and reject ambiguous markets.
- Keep first proof Python/offline to avoid wasting time on latency infrastructure before signal exists.

**Pre-execution checklist:**

- [ ] Current alpha closeout remains documented and not reopened.
- [ ] All new artifacts have advisory-only and not-for-runtime-policy fields.
- [ ] No trading credentials or order submit paths are touched.
- [ ] Source/fetch/book timestamps are represented separately in schema.
- [ ] Mapping acceptance requires explicit station/gridpoint/source evidence.
- [ ] Report can produce `KILL` as a successful outcome.

---

## Reverse premortem

**Frame:** 6 months from now we ignored this proof and that was a mistake.

**Missed opportunity:** Weather markets grew with enough recurring liquidity, while public-source updates still caused 5-20 minute repricing delays in certain city/threshold segments.

**Signal we missed:** Point-in-time book snapshots repeatedly showed stale executable asks/bids after NWS forecast or observation updates, with positive after-cost replay across multiple cities and dates.

**Cheap test that would have caught it:** The bounded 1-2 week proof above: no live trading, pre-mapped markets, official source snapshots, executable book replay, and LCB review.

---

## Promotion rule after proof

If the proof passes, the next stage is **not live trading**. It is a new plan for a stricter paper-proof design:

- longer observe period;
- more cities/categories;
- stricter settlement audit;
- platform-specific fee validation;
- CLOB V2 read/write compatibility review only if needed for future paper intent;
- independent adversarial review;
- explicit operator approval before any execution-path work.

If the proof fails, archive the report and do not pivot immediately to sports/crypto/news. First identify whether the failure was:

- no source-to-market lag;
- no executable liquidity;
- bad mapping;
- bad model;
- high costs;
- insufficient data.

Only a failure diagnosis can justify the next hypothesis.
