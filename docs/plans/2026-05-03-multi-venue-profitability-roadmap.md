# Multi-Venue Profitability Roadmap

> **Status as of 2026-05-13:** historical/source roadmap. The active central denominator for future development and `% complete` reports is `docs/plans/2026-05-13-central-alpha-factory-development-plan.md`.

> **For Hermes:** implement this roadmap as narrow TDD slices on the active PR branch. Preserve observe/paper-only semantics until the explicit live-canary gates pass.

**Goal:** Move `ai-screener` from Polymarket-only evidence hardening toward a multi-venue Polymarket + Hyperliquid HIP-4 research stack that proves executable after-cost edge before any live trading.

**Architecture:** Normalize venue-specific markets and books into venue-agnostic outcome contracts, require strict settlement equivalence before cross-venue comparisons, calculate executable quotes from bid/ask/depth/VWAP, and promote only advisory paper/shadow diagnostics until profitability, stability, capacity, and readiness gates are satisfied.

**Non-goal:** This roadmap does not enable live trading, signer/private-key usage, `/exchange` submit paths, or runtime policy changes.

---

## North star

Build an evidence-first multi-venue prediction-market stack:

```text
Polymarket + Hyperliquid HIP-4
        ↓
normalized markets / outcome contracts / books
        ↓
strict semantic + settlement matching
        ↓
executable quotes: bid/ask/depth/VWAP/fees/slippage
        ↓
paper/shadow PnL + markouts + scorecards
        ↓
out-of-sample stability + capacity proof
        ↓
human-in-loop alerts
        ↓
tiny live canary only after gates
```

Do not treat scanner activity or promoted candidates as profit proof. The proof chain is:

```text
signal
→ realistic executable entry/fill
→ fill/depth/cost evidence
→ markout / resolution outcome
→ net PnL after fees/spread/slippage/adverse selection
→ stable by family/segment/OOS windows
→ capacity supports intended size
→ live-vs-shadow divergence acceptable
```

## Current foundation in PR #20

PR #20 already establishes the evidence foundation:

- fail-closed CLOB evidence;
- no fake zero-spread one-sided books;
- typed ingest degradation telemetry;
- tradability / CLOB constraints preservation;
- outcome parity only from executable bid/ask evidence;
- shadow PnL orderbook-walk VWAP/depth;
- scorecard execution-quality diagnostics;
- initial Hyperliquid HIP-4 observe-only scaffold:
  - strict description parser;
  - asset/token encoding;
  - normalized orderbook model;
  - one-sided book block.

## Phase 0 — close PR #20 as Evidence Foundation

**Goal:** Make PR #20 a coherent foundation rather than an endless mixed feature PR.

Tasks:

1. Preserve this roadmap in `docs/plans/`.
2. Audit PR #20 for no live/signer/runtime-policy changes.
3. Ensure every diagnostic/reporting field is advisory-only or explicitly not for runtime policy when applicable.
4. Run final validation:
   - `git diff --check`
   - `./scripts/lint.sh`
   - `./scripts/test.sh`
   - `./scripts/build.sh`
   - added-line/static secret scan
5. Update PR body with final stacked slice list and validation.

Exit criteria:

- PR body honestly states this is evidence foundation, not profitability proof.
- No live trading, signer, private key, or runtime-policy behavior is enabled.

## Phase 1 — Hyperliquid observe-only data layer

**Goal:** Collect HIP-4 data safely without live execution or unstable assumptions.

### Slice 1.1 — Hyperliquid REST client, no SDK, observe-only

Files:

- Create: `src/clients/hyperliquid_client.py`
- Test: `tests/clients/test_hyperliquid_client.py`

Scope:

- `POST /info` only.
- Methods:
  - `outcome_meta()`
  - `all_mids()`
  - `l2_book(coin)`
  - optionally `spot_meta_and_asset_ctxs()`
- No `/exchange`.
- No signer/private-key/API-wallet logic.
- Bounded timeout/retry behavior.
- Endpoint and schema failures surface typed degradation instead of fake normal empty data.

TDD checks:

- request body for `{"type": "outcomeMeta"}`;
- l2Book request body;
- endpoint failure becomes typed degradation;
- malformed response becomes schema miss;
- allMids is not marked executable evidence.

### Slice 1.2 — Hyperliquid outcome ingestor

Files:

- Create: `src/ingest/hyperliquid_outcome_ingestor.py`
- Test: `tests/ingest/test_hyperliquid_outcome_ingestor.py`
- Fixtures:
  - `tests/fixtures/hyperliquid/outcome_meta.json`
  - `tests/fixtures/hyperliquid/l2_book_yes_no.json`

Scope:

- Read `outcomeMeta`.
- Parse descriptions with the strict parser.
- Build `OutcomeContractKey`.
- Fetch l2Book per side.
- Build `NormalizedOrderBook`.
- Block one-sided/empty books.
- Never use allMids as executable price.

Artifacts/counters:

- `hyperliquid_outcomes_seen`
- `hyperliquid_outcomes_parse_failed`
- `hyperliquid_books_valid`
- `hyperliquid_books_one_sided`
- `hyperliquid_books_schema_miss`
- `hyperliquid_degraded`
- `hyperliquid_degradation_reasons`

### Slice 1.3 — run_cycle observe artifacts, disabled by default

Files:

- Modify: `src/run_cycle.py`
- Test: `tests/test_run_cycle.py`

Config defaults:

- `AI_SCREENER_ENABLED_VENUES=polymarket`
- `AI_SCREENER_HYPERLIQUID_OBSERVE_ENABLED=false`
- `AI_SCREENER_HYPERLIQUID_ENV=mainnet|testnet`
- `HYPERLIQUID_API_URL`
- `HYPERLIQUID_TESTNET_API_URL`

Rules:

- Polymarket-only behavior remains unchanged.
- If Hyperliquid is disabled, no Hyperliquid calls occur.
- If enabled, only observe summary/artifacts are emitted.
- No runtime policy effect.

Exit criteria for Phase 1:

- Observe cycle can emit Hyperliquid artifacts.
- One-sided books are blocked.
- No signals or trades are generated from Hyperliquid yet.

## Phase 2 — normalized multi-venue model

**Goal:** Compare venues correctly instead of matching by title similarity.

Slices:

1. Add `NormalizedOutcomeMarket` to `src/venues/models.py`.
2. Add Polymarket adapter in `src/venues/polymarket_adapter.py`.
3. Add venue evidence artifacts in `src/reporting/venue_artifacts.py`.

Required fields:

- venue;
- venue market id;
- venue token/asset id;
- normalized event id;
- side;
- underlying;
- expiry;
- target;
- settlement source;
- contract class;
- rules/source evidence;
- quote/book evidence status.

Exit criteria:

- Polymarket and Hyperliquid are represented in one schema.
- No trading signals are generated by this layer.
- Artifacts explain why a market is not matchable/executable.

## Phase 3 — strict settlement/equivalence matching

**Goal:** Prevent fake cross-venue arbitrage from settlement-source mismatch.

Files:

- Create: `src/semantics/venue_equivalence.py`
- Create: `src/signals/cross_venue_matching.py`
- Test with fixtures for exact, near, source mismatch, time mismatch, threshold mismatch, and ambiguous rules.

Classes:

- `EXACT`
- `SOURCE_MISMATCH`
- `TIME_MISMATCH`
- `THRESHOLD_MISMATCH`
- `AMBIGUOUS_RULES`
- `NEAR_EQUIVALENT`
- `NO_MATCH`

Rule:

- Cross-venue trade candidates require `EXACT`.
- Every other class is monitor/research-only.

Exit criteria:

- No cross-venue opportunity can be produced without exact settlement/source equivalence.

## Phase 4 — executable opportunity diagnostics, paper-only

**Goal:** Calculate opportunities only from executable bid/ask/depth evidence.

Slices:

1. `src/signals/hyperliquid_parity.py`
   - same-venue side parity:
     - `ask_side0 + ask_side1 + costs < 1`
     - `bid_side0 + bid_side1 - costs > 1`
   - advisory/paper-only.
2. `src/signals/cross_venue_outcome_arbitrage.py`
   - cross-venue complement opportunity only for exact matches.
3. `src/validation/cross_venue_ev.py`
   - after-cost EV fields and blockers.

Required gates:

- exact equivalence;
- both books two-sided;
- fill capacity >= min notional;
- spread <= cap;
- quote age <= cap;
- fee model available;
- settlement source exact.

Exit criteria:

- Paper-only opportunity feed exists.
- No row is actionable without exact source + executable fill.
- allMids is never executable evidence.

## Phase 5 — forecast/fair-value layer for crypto binaries

**Goal:** Separate model-based relative value from true arbitrage.

Files:

- Create: `src/forecast/hyperliquid_binary_price_model.py`
- Extend forecast validation/scorecards as needed.

Baseline inputs:

- current underlying mark;
- target distance bps;
- time to expiry;
- realized volatility;
- simple lognormal probability baseline.

Outputs:

- `model_probability`
- `market_executable_probability`
- `probability_edge_bps`
- `uncertainty_margin_bps`
- `positive_after_cost`

Exit criteria:

- Forecast alpha is evaluated against market-implied baseline.
- No live escalation if the model does not improve economic selection after costs.

## Phase 6 — out-of-sample stability + suppression

**Goal:** Stop one lucky window from becoming a live candidate.

Labels:

- `stable_positive`
- `insufficient_window_evidence`
- `negative_or_decaying`
- `unstable_positive`

Scope:

- cross-venue exact;
- Hyperliquid parity;
- fair-value binary signals;
- Polymarket-only families.

Exit criteria:

- Bad families are clearly suppressed/advisory-kill.
- Positive families have OOS proof, not latest-window luck.
- `stable_positive` unlocks only deeper review, not live trading.

## Phase 7 — operational observe deployment

**Goal:** Collect 2–4 weeks of real observe data.

Monitor:

- outcomes seen;
- valid books;
- one-sided/empty rate;
- schema misses;
- quote freshness;
- exact match count;
- source mismatch count;
- paper opportunities before/after costs;
- realized markouts;
- scorecard labels;
- degradation trend.

Success is not “many signals”. Success is clean data, low false-executable rate, exact matches, paper opportunities surviving costs, and no hidden degradation.

## Phase 8 — human-in-loop alert product

**Goal:** Produce useful operator/trader intelligence before live automation.

Alert/report fields:

- opportunity family;
- exact/near/source mismatch;
- executable price/depth;
- after-cost edge;
- blockers;
- recommended action:
  - ignore;
  - monitor;
  - human-review;
  - paper-watch;
  - candidate-canary-review.

## Phase 9 — tiny live canary only after gates

Live canary requires all gates:

- minimum shadow trade candidates reached;
- minimum resolved/markout samples reached;
- mean net shadow PnL > 0;
- median net shadow PnL >= 0;
- lower confidence bound >= 0;
- drawdown proxy within cap;
- capacity p10 >= intended order size;
- forecast/EV diagnostics agree;
- exact settlement/source or same-venue mechanics validated;
- fee model validated;
- live readiness blockers clear;
- kill switch, caps, and live-vs-shadow divergence telemetry ready.

Canary shape:

- one family/segment;
- tiny notional;
- one order / bounded daily cap;
- no auto-scaling;
- immediate stop conditions;
- explicit live-vs-shadow divergence report.

## Premortem

**Frame:** 6 months from now this roadmap failed.

**Most likely failure:** many modules were added, but the evidence loop stayed weak. Reports looked impressive while opportunities depended on ambiguous settlement source, stale quotes, or missing depth.

**Most dangerous failure:** cross-venue “arbitrage” was not arbitrage because Polymarket and Hyperliquid resolved through different sources/rules despite similar title/target/expiry. Even small live tests created misleading confidence and bad operational precedent.

**Hidden assumption:** Hyperliquid HIP-4 will be stable and Polymarket-like enough to quickly trade. Treat this as false until observe/paper evidence proves otherwise.

**Plan changes from premortem:**

- Hyperliquid starts observe-only.
- `allMids` is forbidden as executable price.
- Cross-venue opportunities require `EXACT` equivalence.
- One-sided/empty/stale books are blockers.
- Scorecards and diagnostics do not change runtime policy.
- Live canary is last, after OOS + capacity + fee + settlement proof.

**Pre-execution checklist for every slice:**

- [ ] TDD RED -> GREEN.
- [ ] No live/signer/private-key/runtime policy changes.
- [ ] Diagnostics are advisory-only where applicable.
- [ ] Targeted tests pass.
- [ ] `git diff --check` passes.
- [ ] `./scripts/lint.sh`, `./scripts/test.sh`, `./scripts/build.sh` pass before publishing.
- [ ] Static secret scan passes.
- [ ] PR body records slice, validation, and non-goals.
