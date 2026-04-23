# Faithful execution/cost model plan

> **For Hermes:** continue on `bot/276792-wave6-runtime-promotion` for this docs-only preflight, then implement with strict TDD and small logical commits. Keep the scope narrow: execution/cost realism only.

## Goal

Replace the current heuristic structural execution-cost estimates with a Polymarket-faithful cost model so `executable_edge_bps` reflects actual venue constraints before any future live expansion: tick size, minimum order size, taker fees, order-delay risk, and residual inventory/unwind risk.

## Why this is the next slice

The repo already has the right high-level architecture:
- point-in-time rules / semantic-risk plumbing,
- same-platform structural-arb search,
- book-level VWAP / partial-fill simulation,
- conservative runtime promotion.

The biggest remaining mismatch vs the practical rollout thesis is now **execution realism**, not idea generation. Right now the structural layer can still overstate edge because it uses a hard-coded fee heuristic and does not carry venue metadata such as tick size, minimum order size, or order delay through the simulation path.

## Research findings already verified

### Official Polymarket docs / upstream behavior

1. Trading fees are documented as:
   - `fee = C × feeRate × p × (1 - p)`
   - the docs point to market fee metadata and per-market inspection via CLOB market info.
2. Order behavior:
   - `FOK` / `FAK` are immediate marketable orders,
   - buy market orders specify **dollars to spend**,
   - sell market orders specify **shares to sell**,
   - post-only is only valid for resting `GTC` / `GTD` orders.
3. Venue constraints:
   - tick sizes are discrete (`0.1`, `0.01`, `0.001`, `0.0001`),
   - invalid minimum size / tick mismatches are explicit order errors,
   - some markets have order delays and clear-on-start behavior.

### Live API probes from this session

Verified against live public endpoints on `2026-04-23`:

1. `GET https://clob.polymarket.com/book?token_id=...` returns:
   - `tick_size`
   - `min_order_size`
   - full `bids` / `asks`
2. `GET https://clob.polymarket.com/tick-size?token_id=...` returns:
   - `minimum_tick_size`
3. `GET https://clob.polymarket.com/fee-rate?token_id=...` returns:
   - `base_fee`
4. `GET https://clob.polymarket.com/markets/<condition_id>` returns:
   - `minimum_order_size`
   - `minimum_tick_size`
   - `seconds_delay`
   - `maker_base_fee`
   - `taker_base_fee`
   - `rewards.min_size`
   - `rewards.max_spread`
   - `tags`
   - `clearBookOnStart`

### Current repo facts

Already present:
- `src/sim/fill_simulator.py` uses book levels when available and emits per-leg fill assumptions.
- `src/strategies/structural_arb_monitor.py` already subtracts spread + slippage + fee floor from displayed edge.
- `src/live/polymarket_submitter.py` already enforces tick rounding and minimum order size before live submission.

Still missing:
- `src/strategies/structural_arb_monitor.py` still uses `fee_floor_bps = 6.0 * leg_count`.
- `src/signals/scenario_parser.py` and `src/signals/features.py` do not carry market constraints / fee metadata into the scan path.
- `src/sim/fill_simulator.py` does not model:
  - tick rounding impact,
  - minimum size blocking,
  - explicit delay penalty,
  - explicit taker-fee math,
  - residual unwind penalty when a pair clips asymmetrically.
- There is no shared microstructure helper between the live submitter and the offline structural simulator, so the two paths can drift.

## Architecture

Keep this slice **fail-closed and taker-first**:

1. Treat structural opportunities as immediate execution (`FOK` / `FAK`-style) until a separate maker/post-only strategy exists.
2. Build one shared Polymarket constraint / fee helper so the simulator and submitter use the same tick-size and minimum-size semantics.
3. Carry venue metadata from CLOB market info into `MarketFeature` so the structural simulator has real constraints rather than static heuristics.
4. Make every cost term explicit and auditable:
   - effective spread,
   - depth/VWAP slippage,
   - taker fee,
   - delay penalty,
   - residual unwind penalty.
5. If any required venue field is missing, default conservatively (haircut or block), never optimistically.

## Non-goals

- No new DSPy / semantic work.
- No compliance / jurisdiction layer.
- No domain-specialization work.
- No multi-venue / Kalshi work.
- No maker-rebate alpha or resting-order strategy in this slice.
- No broad storage migration unless new telemetry proves necessary.

## Files to modify

Primary:
- Create: `src/clients/polymarket_constraints.py`
- Modify: `src/clients/polymarket_client.py`
- Modify: `src/ingest/polymarket_ingestor.py`
- Modify: `src/signals/features.py`
- Modify: `src/signals/scenario_parser.py`
- Modify: `src/sim/fill_simulator.py`
- Modify: `src/strategies/structural_arb_monitor.py`
- Modify: `src/strategies/structural_monitor.py`
- Modify: `src/live/polymarket_submitter.py`

Only if new top-level telemetry fields are added:
- Modify: `src/storage.py`
- Modify: `src/run_cycle.py`

Tests:
- `tests/clients/test_polymarket_client.py`
- `tests/ingest/test_polymarket_ingestor.py`
- `tests/signals/test_scenario_parser.py`
- `tests/sim/test_fill_simulator.py`
- `tests/strategies/test_structural_arb_monitor.py`
- `tests/strategies/test_structural_monitor.py`
- `tests/live/test_polymarket_submitter.py`
- Optional if telemetry schema changes: `tests/test_storage.py`, `tests/test_storage_jsonl.py`, `tests/test_run_cycle.py`

## Planned TDD slices

### Slice 1 — plumb real venue constraints into market features

Add failing tests that prove:
- `PolymarketClient` can fetch and normalize CLOB market info for a `condition_id`,
- `PolymarketIngestor.collect_market_bundle()` attaches market-info metadata to bundles,
- `parse_scenario_snapshot()` / `parse_market_features()` promote these fields into `MarketFeature`.

Fields to plumb now:
- `minimum_tick_size`
- `minimum_order_size`
- `seconds_delay`
- `maker_base_fee`
- `taker_base_fee`
- `rewards_min_size`
- `rewards_max_spread`
- `clear_book_on_start`
- `market_tags`

Implementation notes:
- prefer one market-info fetch per market (`/markets/<condition_id>`) rather than per-token fee/tick fetches when possible,
- keep `get_book()` as the fallback source for `tick_size` / `min_order_size` if market info is absent,
- do not guess units silently: normalize them once in a helper and test them explicitly.

### Slice 2 — extract shared Polymarket constraint / fee helpers

Add failing tests around a new shared helper module (`src/clients/polymarket_constraints.py`) that covers:
- extracting tick size from market-info or book payloads,
- extracting minimum order size from market-info or book payloads,
- coercing price to tick exactly like the live submitter,
- exposing normalized delay / fee metadata for the simulator.

Then refactor `src/live/polymarket_submitter.py` to import those helpers instead of maintaining a private copy.

This slice is important because otherwise the simulator and live path will drift again.

### Slice 3 — replace heuristic fee floor with venue-faithful cost terms in the fill simulator

Add failing tests for:
- tick rounding degrades or kills an apparent edge,
- minimum order size blocks tiny fills that currently look executable,
- `seconds_delay` adds a conservative latency haircut,
- pair fee cost is derived from per-leg taker fees rather than `6.0 * leg_count`,
- clipped pairs receive an explicit residual-unwind penalty instead of only a generic fill-status downgrade.

Then implement in `src/sim/fill_simulator.py`:
- per-leg tick-rounded execution price,
- minimum-size enforcement / fail-closed blocking,
- fee calculation from venue metadata,
- delay penalty term,
- residual-unwind penalty for clipped pairs,
- explicit per-leg exported assumptions such as:
  - `tick_size`
  - `minimum_order_size`
  - `fee_bps`
  - `fee_notional`
  - `delay_seconds`
  - `delay_penalty_bps`
  - `unwind_penalty_bps`
  - `size_rounded`

### Slice 4 — integrate the new cost terms into structural scoring and telemetry

Add failing tests that prove:
- `StructuralArbAssessment.fee_floor_bps` is now the actual simulated pair fee burden,
- `executable_edge_bps` subtracts spread + depth/VWAP slippage + fees + delay + unwind costs,
- opportunities with residual inventory risk are downgraded for the right reason,
- leg fill assumptions exported by `structural_monitor` carry the new microstructure fields.

Then update:
- `src/strategies/structural_arb_monitor.py`
- `src/strategies/structural_monitor.py`

Prefer to keep the first implementation within the existing exported fields when possible. Only widen `storage.py` / `run_cycle.py` if the new cost terms cannot be audited cleanly through `structural_leg_fill_assumptions` plus existing pair fields.

## Disputed points to resolve during implementation

These are the only open technical ambiguities worth checking before coding the corresponding line:

1. **Fee units:**
   - confirm whether `base_fee` / `maker_base_fee` / `taker_base_fee` should be interpreted as bps directly or as the documented `feeRate` that still needs scaling.
   - expected source of truth: Polymarket docs + upstream `py-clob-client` behavior.
2. **Delay penalty shape:**
   - the venue exposes `seconds_delay`, but not the exact expected adverse-selection model.
   - implement as an explicit conservative haircut, not fake precision.
3. **Residual unwind modeling:**
   - scan-time data cannot know the exact future unwind book.
   - initial implementation should use a bounded conservative unwind penalty based on the opposite-side book, not a pretend exact fill.

## Validation

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

Targeted RED/GREEN loops:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/clients/test_polymarket_client.py tests/ingest/test_polymarket_ingestor.py tests/signals/test_scenario_parser.py`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_polymarket_submitter.py`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/sim/test_fill_simulator.py tests/strategies/test_structural_arb_monitor.py tests/strategies/test_structural_monitor.py`
- If telemetry fields widen: `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/test_storage.py tests/test_storage_jsonl.py tests/test_run_cycle.py`

## Blocker criteria

Stop and report if any of these becomes true:
- the live API does not expose enough fee metadata to model taker costs without guessing units,
- accurate residual-unwind modeling would require state that does not exist in scan-time snapshots,
- sharing constraint helpers with `polymarket_submitter.py` would force a large behavior-changing submitter refactor instead of a pure extraction,
- new telemetry fields trigger wider persistence churn than this narrow slice justifies.

## Immediate next execution order

1. Plumb CLOB market info into `MarketFeature`.
2. Extract shared tick/min-size helpers and refactor the submitter to use them unchanged.
3. Upgrade `fill_simulator.py` with fee / delay / unwind terms.
4. Swap `structural_arb_monitor.py` off the `6 bps × legs` heuristic.
5. Only then decide whether extra top-level telemetry fields are worth the schema touch.

## Implementation evidence

Completed in `bot/276792-wave6-runtime-promotion`:

| Plan item | Evidence |
| --- | --- |
| CLOB market info reaches `MarketFeature` | `PolymarketClient.get_clob_market_info()`, `PolymarketIngestor.collect_market_bundle()`, and `parse_market_features()` now carry `minimum_tick_size`, `minimum_order_size`, `seconds_delay`, maker/taker fees, rewards, tags, and `clear_book_on_start`. |
| Shared constraints helper prevents submitter/simulator drift | `src/clients/polymarket_constraints.py` owns market-info normalization plus submitter-compatible tick coercion; `src/live/polymarket_submitter.py` imports it for tick/min-size checks. |
| Simulator replaces heuristic execution costs | `src/sim/fill_simulator.py` models adverse tick rounding, minimum-size blocking, taker fee burden, delay haircut, and residual-unwind penalty in exported leg assumptions. |
| Structural scoring uses simulated fee burden | `src/strategies/structural_arb_monitor.py` sets `fee_floor_bps` from `simulation.fee_burden_bps`; `structural_pair_cost_floor_bps` now reflects spread + depth/delay/unwind reserve + simulated fees. |
| Telemetry stayed narrow | No storage or run-cycle schema widening was required; the new audit fields are exported through existing `structural_leg_fill_assumptions` plus existing pair-level fields. |
