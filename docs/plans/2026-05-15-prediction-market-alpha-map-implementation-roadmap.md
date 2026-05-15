# Prediction-Market Alpha Map Implementation Roadmap

> **For Hermes:** Use strict TDD for code slices, bounded diff-only review for risk-bearing reporting/evidence changes, and OpenClaw PR workflow. Keep all work advisory-only unless the user explicitly approves a separate runtime/live PR.

**Goal:** Convert the May 15, 2026 Polymarket/Kalshi/Hyperliquid alpha map into an implementation sequence that finds executable, evidence-backed research candidates without pretending that observe rows are trade authorization.

**Architecture:** Build a research-first alpha stack around four engines: constraint graph, crypto outcome pricing, official-source staleness, and rules/resolution risk. Every engine emits typed advisory candidates with executable bid/ask, fee/slippage/resolution-risk haircuts, evidence provenance, and fail-closed blockers before candidates can reach the existing paper-review funnel.

**Tech Stack:** Python, existing `src/signals`, `src/venues`, `src/forecast`, `src/validation`, `src/reporting`, observe cycle artifacts, pytest, `./scripts/audit_gates.sh`.

**Safety boundary:** No live submit/cancel/replace, no signer/private-key paths, no `/exchange` enablement, no runtime policy authorization, no MNPI/insider data. Public data only. Outputs are `advisory_only=true`, `not_for_runtime_policy=true`, `paper_execution_authorized=false`, `live_execution_authorized=false` until a later explicit approval gate.

---

## Source thesis distilled

The alpha map does **not** say “predict better than the crowd.” It says to find markets where formal evidence and executable prices disagree:

1. Formal resolution text beats headlines.
2. Stale executable prices after public source updates are more promising than vibes.
3. Logical constraints between related markets are cleaner than broad forecasting.
4. Crypto timestamp binaries/ranges can be modelled from external liquid markets.
5. Maker/passive liquidity can be profitable, but only after queue/adverse-selection modelling.
6. Resolution ambiguity, MNPI risk, thin books, and missing exits must haircut or block candidates.

Implementation consequence: prioritize deterministic candidate discovery and falsification over adding more aggregate dashboards.

---

## Premortem

**Frame:** Six months from now this alpha-map roadmap failed.

**Most likely failure:** We tried to ingest every venue/feed/category at once. The system produced thousands of “interesting” rows but no candidate had complete rule parsing, executable prices, costs, freshness, fill replay, and resolution-risk haircuts. It looked busy and still was not monetizable.

**Most dangerous failure:** We confused advisory opportunity rows with executable permission. A stale-news or ambiguous-resolution candidate reached paper/live-shaped outputs without strict public-source provenance, rule semantics, or fill/replay evidence. That would recreate exactly the false-confidence failure the current funnel was built to prevent.

**Hidden assumption:** At least one of the alpha classes has enough clean executable depth after costs and ambiguity haircuts. That is unproven; a valid outcome is explicit falsification: no edge after fees/spreads/risk.

**Plan changes from premortem:**
- Start with constraint graph + crypto timestamp binaries because they have the cleanest formal models and lowest semantic ambiguity.
- Add a universal `AlphaCandidateEvidence` contract before building more scanners.
- Require `public_source_provenance`, executable bid/ask, cost model, freshness, and resolution-risk status on every candidate row.
- Keep maker/liquidity provision as diagnostics only until queue-position and adverse-selection evidence exists.
- Treat Kalshi/weather/macro as watchlist/source adapters first, not execution candidates, until API/rules/fee assumptions are verified.

**Pre-execution checklist:**
- [ ] Confirm current target branch/PR and whether PR #26 is merged before stacking code.
- [ ] RED tests first for every candidate promotion path.
- [ ] Every candidate class has explicit falsification/no-edge output.
- [ ] No private/insider source adapters; public-source provenance only.
- [ ] Full `./scripts/audit_gates.sh` and bounded diff-only review before publish.

---

## Acceptance Gate

This roadmap is complete when `ai-screener` emits a unified advisory `prediction_market_alpha_map` artifact/report with:

- venue coverage: Polymarket and Hyperliquid first; Kalshi via rules/watchlist adapter once API assumptions are verified;
- candidate families:
  - `constraint_violation`;
  - `crypto_timestamp_binary_pricing`;
  - `official_source_staleness`;
  - `rules_resolution_mispricing`;
  - `maker_liquidity_diagnostic`;
- for every row:
  - stable candidate key;
  - venue/market/outcome identity;
  - formal rule/resolution source fields;
  - executable bid/ask and depth;
  - estimated fees, slippage, and resolution-risk haircut;
  - public source provenance;
  - freshness status;
  - fill-replay eligibility status;
  - `expected_edge_after_costs` or explicit `edge_unavailable_reason`;
  - `advisory_only=true`, `not_for_runtime_policy=true`;
- blocker taxonomy:
  - `missing_executable_price`;
  - `missing_public_source_provenance`;
  - `ambiguous_resolution_rules`;
  - `constraint_not_exact`;
  - `fee_or_slippage_unavailable`;
  - `quote_freshness_not_ready`;
  - `fill_replay_missing`;
  - `mnpi_or_sensitive_source_risk`;
  - `thin_book_or_exit_liquidity_risk`;
- snapshot integration with the existing money-readiness / paper-review funnel;
- zero execution authorization.

---

## Priority order

### Track 1 — Constraint graph engine, first

**Why first:** It is mostly math and executable price consistency, not broad prediction.

Scope:
- Polymarket multi-outcome baskets from Gamma event/market grouping.
- Threshold ladders: `P(X > high) <= P(X > low)`.
- Time nesting: `P(by early) <= P(by later)`.
- Cross-venue duplicate/exact candidates only after existing exactness gates pass.

Acceptance:
- emits candidate rows only when relationships are exact or explicitly classified as non-exact;
- uses executable bid/ask/depth, never last trade;
- reports no-edge/falsified rows when sum/monotonicity is clean after costs.

Likely files:
- Create/modify: `src/signals/constraint_graph.py`
- Modify: `src/run_cycle.py`
- Modify: `src/reporting/cycle_artifacts.py`
- Test: `tests/signals/test_constraint_graph.py`
- Test: `tests/reporting/test_cycle_artifacts.py`

### Track 2 — Crypto timestamp/range pricing engine

**Why second:** HIP-4 and crypto binaries are high-priority in the alpha map and can use external liquid price/vol inputs.

Scope:
- Hyperliquid HIP-4 outcome discovery and identity normalization.
- BTC/HYPE/ETH timestamp binary/range candidate rows.
- Probability estimate from explicit spot/forward/vol/clock provenance.
- Fail closed if settlement source/oracle/expiry/target/side polarity is missing.

Acceptance:
- no probability from numeric inputs alone; sources must be explicit;
- source-local parsing only, no mixed-field target/underlying inference;
- edge is after fee/slippage/resolution-risk haircut;
- still advisory-only.

Likely files:
- Modify: `src/ingest/hyperliquid_outcome_ingestor.py`
- Modify: `src/venues/hyperliquid_outcome_parser.py`
- Modify: `src/forecast/hyperliquid_binary_price_model.py`
- Modify/create: `src/signals/crypto_outcome_pricing.py`
- Test: `tests/ingest/test_hyperliquid_outcome_ingestor.py`
- Test: `tests/forecast/test_hyperliquid_binary_price_model.py`

### Track 3 — Rules/resolution risk parser

**Why third:** The map correctly says edge dies when “event happened” differs from “market resolves Yes.”

Scope:
- Extract deadline, timezone, source, boundary operator, and verb semantics:
  - `announce`;
  - `launch`;
  - `available`;
  - `confirmed`;
  - `above/below/equal`;
  - `at least/more than/exceeds`.
- Emit resolution-risk blockers/haircuts instead of optimistic fair value.
- Flag ambiguous/sensitive markets for skip/small-size diagnostics.

Acceptance:
- ambiguous rules cannot produce paper-review candidates;
- boundary/equality conditions are explicit;
- source must be public and named;
- no “credible reporting” assumption without source classification.

Likely files:
- Create/modify: `src/semantics/resolution_rules.py`
- Modify: `src/semantics/venue_equivalence.py`
- Test: `tests/semantics/test_resolution_rules.py`

### Track 4 — Official-source staleness engine

**Why fourth:** This is high-alpha but source-specific. Build the generic contract first, then adapters.

Scope:
- Public source update artifact contract:
  - source name;
  - URL/API endpoint;
  - observed timestamp;
  - market rule mapping;
  - expected direction/magnitude;
  - confidence and ambiguity.
- Initial adapters as dry-run/watchlist only:
  - crypto mark/oracle/spot feeds;
  - GitHub releases/blog/RSS/app metadata for tech/product launch markets;
  - NOAA/NHC skeleton for weather;
  - BLS/Fed/Kalshi macro watchlist after API/rules verification.

Acceptance:
- stale signal cannot become candidate without mapping to formal market rule;
- source update must be public and reproducible;
- stale-book candidate requires executable bid/ask and quote freshness.

Likely files:
- Create: `src/signals/public_source_staleness.py`
- Create: `src/ingest/public_sources.py`
- Test: `tests/signals/test_public_source_staleness.py`

### Track 5 — Alpha score and unified shortlist

**Why fifth:** Scoring before evidence contracts is decoration. Scoring after contracts is useful triage.

Score shape from the map:

```text
score =
  2.0 * logical_constraint_violation
+ 1.5 * public_source_staleness
+ 1.2 * model_edge_after_costs
+ 1.0 * liquidity_score
+ 0.8 * cross_venue_confirmed
- 1.5 * resolution_ambiguity
- 1.2 * manipulation_risk
- 1.0 * mnpi_or_sensitive_source_risk
- 0.8 * exit_liquidity_risk
```

Acceptance:
- score is not an authorization gate;
- missing risk terms block or lower confidence, never default to clean;
- final shortlist max 1-3 candidates and remains paper-review only.

Likely files:
- Create: `src/reporting/prediction_market_alpha_map.py`
- Modify: `scripts/analyze_money_readiness_snapshot.py`
- Test: `tests/reporting/test_prediction_market_alpha_map.py`
- Test: `tests/scripts/test_analyze_money_readiness_snapshot.py`

---

## 5-day MVP sequence

### Day 1 — Candidate evidence contract and artifact skeleton

**Objective:** Create a shared advisory candidate schema before any venue-specific implementation.

Steps:
1. Add RED fixture proving a candidate with missing public provenance is blocked.
2. Add RED fixture proving a candidate with missing executable bid/ask is blocked.
3. Implement `AlphaCandidateEvidence` helpers or typed dict/dataclass.
4. Add cycle artifact placeholder `prediction_market_alpha_map` with zero candidates and explicit blockers.
5. Run targeted tests.

### Day 2 — Polymarket constraint graph MVP

**Objective:** Detect exact multi-outcome/threshold/time-nesting opportunities from existing Polymarket market/event data.

Steps:
1. Add RED basket underround/overround fixture using executable asks/bids.
2. Add RED monotonic threshold violation fixture.
3. Implement relationship classifier with exact/non-exact blocker reasons.
4. Emit candidates with after-cost edge and no-edge rows.
5. Integrate into cycle artifacts.

### Day 3 — Hyperliquid HIP-4 crypto binary pricing MVP

**Objective:** Price crypto timestamp binaries/ranges only when identity/source/probability provenance is complete.

Steps:
1. Add RED fixture for missing outcomeMeta/settlement source blocking probability.
2. Add RED fixture for explicit BTC binary with spot/vol/clock sources producing advisory probability.
3. Implement probability row and edge-after-cost calculation.
4. Preserve runtime bridge disabled.
5. Run targeted tests.

### Day 4 — Rules/resolution risk and source-staleness contract

**Objective:** Prevent headline trading by requiring formal rule mapping.

Steps:
1. Add RED tests for ambiguous `launch/announce/confirmed/by date/above equal` rules.
2. Implement parser fields and blockers.
3. Add public-source update contract and stale-signal blocked/unblocked fixtures.
4. Wire resolution-risk haircut into candidate evidence.
5. Run targeted tests.

### Day 5 — Unified alpha map snapshot + paper-only shortlist

**Objective:** Show top 1-3 advisory candidates or exact blockers in `analyze_money_readiness_snapshot.py`.

Steps:
1. Add RED snapshot test for ranked candidates with all evidence complete.
2. Add RED snapshot test for zero-candidate/falsified no-edge state.
3. Implement `prediction_market_alpha_map` snapshot block.
4. Run `./scripts/audit_gates.sh`.
5. Run bounded diff-only review.
6. Publish one cumulative PR comment with plan compliance and blockers.

---

## Explicit non-goals for this roadmap

- No live execution.
- No canary/deploy enablement.
- No signer/private-key changes.
- No use of private chats, leaked documents, or non-public sensitive information.
- No maker quoting until queue position, adverse selection, inventory, and cancel/replace safety are separately modelled.
- No treating Kalshi/Hyperliquid fee/settlement assumptions as true until current docs/API responses are verified.

---

## Implementation progress

- Progress basis: 5 tracks / 5-day MVP sequence.
- Complete: 5/5 (`100%`).
- Current status: Day 1 + Day 2 + Day 3 + Day 4 + Day 5 MVP foundation implemented in PR #26:
  - `src/reporting/prediction_market_alpha_map.py` adds the advisory candidate evidence contract and fail-closed artifact builder.
  - `src/signals/constraint_graph.py` adds the Polymarket constraint graph MVP for multi-outcome underround and threshold-monotonicity violations.
  - `src/signals/crypto_outcome_pricing.py` adds advisory Hyperliquid HIP-4 crypto timestamp/range pricing rows with explicit spot/vol/clock provenance, executable bid/ask/depth, settlement/expiry/target/side blockers, after-cost edge, and no-edge falsification.
  - `src/semantics/resolution_rules.py` adds the Day 4 rules/resolution-risk parser for deadline timezone, source classification, boundary operator, and verb semantics.
  - `src/reporting/prediction_market_alpha_map.py` now scores advisory candidates, emits a max-3 paper-only shortlist, and reports no-edge falsification state without authorizing execution.
  - `scripts/analyze_money_readiness_snapshot.py` now surfaces a separate broad same-venue discovery/reprobe layer from stable public `candidate_evidence` rows, without promoting those rows into paper-funnel readiness.
  - `src/run_cycle.py` now wires the artifact contract to a bounded, opt-in, read-only Polymarket CLOB `get_book` collector (`AI_SCREENER_BROAD_SAME_VENUE_REPROBE_ENABLED`, default off) over stable official/platform broad rows.
  - `src/reporting/broad_same_venue_reprobe.py` adds the advisory fresh-quote reprobe artifact builder for bounded broad same-venue rows, with bid/ask/spread/freshness blockers, top-of-book fill-capacity diagnostics, explicit-provenance fair-value probability attachment, fair-value unavailable reason/repair-label diagnostics, fail-closed after-cost edge diagnostics, and execution authorization forced false.
  - `src/reporting/forecast_scorecard_repair.py` adds the advisory-only forecast-scorecard repair artifact (`forecast-scorecard-repair-cycle-*.json`) so no-accepted-segment states become an explicit offline market-baseline calibration experiment queue rather than an implicit blocker, with segment-level repair actions/top segments, quantitative repair gaps for probability-calibration vs after-cost-economics failures, and shadow calibration candidate/gap-reduction diagnostics; `src/run_cycle.py` also surfaces and summarizes shadow-calibrated forecast probability candidates in unavailable advisory probability evidence without setting `forecast_probability` or satisfying runtime/FV provenance.
  - `scripts/analyze_money_readiness_snapshot.py` now surfaces `broad-same-venue-reprobe-cycle-*.json` artifacts fail-closed next to broad discovery, including fill-capacity, fair-value, fair-value repair-label, and after-cost diagnostic counts, plus the forecast-scorecard repair artifact and repair-label/rejection-reason/action/gap/shadow-calibration/top-segment counts.
  - `src/reporting/hyperliquid_probability_artifacts.py` now carries executable price/depth and settlement fields needed by the crypto pricing candidate layer.
  - `tests/reporting/test_prediction_market_alpha_map.py` covers missing public provenance, missing executable bid/ask, complete advisory candidates, max-3 alpha-score shortlist ranking, missing risk-term blockers, no-edge falsification state, and execution authorization staying false.
  - `tests/signals/test_constraint_graph.py` covers underround candidates, no-edge/falsification rows, missing executable-price blockers, and threshold monotonicity violations.
  - `tests/signals/test_crypto_outcome_pricing.py` covers after-cost candidates, missing provenance/probability, missing identity/settlement/side/target/expiry blockers, and no-edge falsification.
  - `tests/semantics/test_resolution_rules.py` covers precise public-source rule extraction, credible-reporting source ambiguity, missing timezone/boundary blockers, and artifact blocker summaries.
  - `src/run_cycle.py` now writes `prediction-market-alpha-map-cycle-*.json` during the cycle only when source artifacts exist, preserving advisory-only/fail-closed execution authorization in summary fields.
  - `tests/test_run_cycle.py` covers source-present alpha-map artifact generation, source-absent no-write behavior, empty-source-artifact no-write behavior, and malformed-source-row no-write behavior.

## Next slice recommendation

MVP loop is complete. Next work should be a hardening/integration pass rather than a new MVP day:

- run another bounded canary and inspect the explicit forecast-scorecard repair artifact to choose the next offline market-baseline calibration slice;
- add official-source staleness adapters as dry-run/watchlist rows;
- add artifact-lineage assertions for the alpha-map path if needed by downstream reports;
- keep all outputs advisory-only until a separate paper-trading authorization PR.

This closes the MVP loop by ranking only evidence-complete advisory rows without turning scores into execution gates.
