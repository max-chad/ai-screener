# Max-money event-graph architecture plan

> **For Hermes:** Use subagent-driven-development skill to implement this plan task-by-task.

**Goal:** Evolve `ai-screener` from a single-venue heuristic signal runner into a semantic event-graph trading system that monetizes rules/semantics, same-platform structural dislocations, maker economics, and market-prior residual edges.

**Architecture:** The end-state system must treat markets as canonical claims with explicit resolution logic, not just titles or prices. The core loop becomes `claim identity -> fair value band -> execution choice (quote/take/hedge/ignore) -> post-trade attribution`, with current governance/regime/live-safety modules preserved as the fail-closed control shell.

**Tech Stack:** Python, Polymarket Gamma/CLOB/Data APIs, JSONL/DuckDB-style point-in-time storage, event/payoff graph, executable-price and fill-quality telemetry, deterministic governance and live safety.

---

## End-state modules

### Module A — Canonical claim / resolution engine
- Parse and snapshot:
  - market slug/question
  - full rules text / description
  - resolution source
  - cutoff / end date / timezone
  - event metadata and neg-risk flags
- Classify relationships across markets/venues:
  - exact equivalent
  - subset/superset
  - overlap
  - mismatch

### Module B — Event/payoff graph
- Represent complements, implication bounds, calendar ladders, exhaustive baskets, and neg-risk conversions as graph constraints.
- Expose graph-aware hedges and basket opportunities.

### Module C — Fair value engine
- Use market price as prior.
- Add domain/horizon calibration, base-rate overlays, semantic ambiguity discounts, and event-type-specific adjustments.
- Output bid-fair / ask-fair / uncertainty band, not a single raw probability.

### Module D — Execution intelligence engine
- Compute executable bid/ask/VWAP from depth.
- Model fee/rebate economics, min-order feasibility, queue/fill probability, and adverse selection.
- Choose between maker quote, taker take, FOK/FAK, GTD, or no-trade.

### Module E — Inventory/internalization engine
- Track net exposure by canonical event / thesis / horizon.
- Internalize inventory, pair legs, and auto-hedge through graph relations.

### Module F — Attribution engine
- Attribute realized edge to semantics, structure, execution quality, or residual forecasting.
- Promote capital toward modules that survive executable accounting.

---

## Roadmap by PR waves

### PR 1 — Canonical claim metadata plumbing
**Objective:** Add the minimum point-in-time semantic market data needed for all later modules.

**Files:**
- Modify: `src/clients/polymarket_client.py`
- Modify: `src/signals/features.py`
- Modify: `src/signals/scenario_parser.py`
- Modify: `src/signals/hypothesis_engine.py`
- Modify: `src/run_cycle.py`
- Modify: `src/storage.py`
- Modify: `src/agents/coordinator.py`
- Test: `tests/clients/test_polymarket_client.py`
- Test: `tests/signals/test_scenario_parser.py`
- Test: `tests/test_storage_jsonl.py`
- Test: `tests/test_run_cycle.py`

**Deliverable:** hypothesis metadata and decision journal rows contain semantic market fields (rules text, resolution source, event identity, neg-risk flags).

### PR 2 — Resolution-risk scanner
**Objective:** Score markets for semantic ambiguity and resolution risk before any alpha logic.

**Files:**
- Create: `src/semantics/resolution_risk.py`
- Modify: `src/signals/scenario_parser.py`
- Modify: `src/signals/hypothesis_engine.py`
- Modify: `src/run_cycle.py`
- Tests: `tests/semantics/test_resolution_risk.py`, targeted updates in signal/run-cycle tests

**Deliverable:** live/promoted candidates expose machine-readable semantic risk flags and fail-closed downgrades where rules are ambiguous.

### PR 3 — Same-platform structural graph
**Objective:** Build the first durable high-upside alpha engine: implication, complement, ladder, and basket logic.

**Files:**
- Create: `src/semantics/claim_graph.py`
- Create: `src/strategies/structural_monitor.py`
- Modify: parser/scanner/runtime wiring
- Tests: new graph and structural-monitor suites

**Deliverable:** alert-quality monitor for executable same-platform structural dislocations.

### PR 4 — Market-prior hybrid fair value overlay
**Objective:** Use calibration as a residual layer, not a black-box oracle.

**Files:**
- Create: `src/valuation/fair_value.py`
- Modify: `src/run_cycle.py`, allocator wiring, reporting
- Tests: `tests/valuation/test_fair_value.py` + run-cycle integration

**Deliverable:** fair-value bands and residual-vs-market ranking with cost-aware trade thresholds.

### PR 5 — Execution intelligence + fill-quality loop
**Objective:** Replace midpoint thinking with executable-edge accounting everywhere.

**Files:**
- Extend live submitter/executor
- Add fill/markout reporting module
- Add more realistic simulation/backtest layers

**Deliverable:** system chooses quote/take/ignore based on expected net PnL after costs and fill quality.

### PR 6 — Inventory internalization / maker layer
**Objective:** Reach the maximum-money form: semantic event-graph market maker / internalizer.

**Files:**
- New inventory, hedge, and quote-management modules
- Runtime allocator/router updates
- Post-trade attribution and exposure controls

**Deliverable:** system monetizes semantics + structure + execution + maker economics together.

---

## Hard strategic rules
- Market title is never authoritative; rules/source/cutoff are authoritative.
- Midpoint is never a trade price.
- Market price is the prior, not the enemy.
- No new alpha family gets promoted without executable accounting.
- Cross-venue arb is downstream of semantic equivalence, never upstream.
- Reward/rebate economics are additive only after fair value and adverse-selection control.

---

## First implementation slice to start now
1. Add canonical claim fields to market parsing.
2. Propagate them into `MarketFeature` / hypothesis metadata.
3. Persist them into decision journal rows.
4. Add tests proving point-in-time semantic metadata survives parse -> feature -> hypothesis -> storage layers.

This slice does not yet make money directly, but it is the first non-optional prerequisite for the maximum-money architecture.