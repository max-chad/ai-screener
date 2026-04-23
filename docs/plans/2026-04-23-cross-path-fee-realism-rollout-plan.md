# Cross-path fee realism rollout plan

> **For Hermes:** continue on `bot/276792-scan-volume-recovery-plan` / `PR #15`. Keep the slice narrowly focused on appendix item **A0.3**. Use strict TDD, small logical commits, and preserve fail-closed live behavior.

## Goal

Replace the remaining flat-fee assumptions in feedback scoring, forecast evaluation, and live buy pre-submit checks with one shared Polymarket taker-fee helper so the repo stops manufacturing fake alpha near mid-price.

## Why this slice is next

Appendix item A0.3 is now the biggest integrity gap left in Phase A0:

- `feedback.py` still subtracts a flat `4 bps` from markout.
- `forecast_eval.py` still uses a flat `cost_bps` gate in simulated monetization.
- `polymarket_submitter.py` still checks buy collateral against raw notional only, even when a buy order is immediately marketable and will incur taker fees.

That means the runtime can already be honest about *which* families are tradable, while still being dishonest about *how much edge survives venue fees*.

## Architecture

Use one shared helper in `src/clients/polymarket_constraints.py` as the source of truth for taker-fee math:

1. Extract per-market taker base fee metadata when it exists.
2. Convert base fee + probability/price into effective fee burden on notional.
3. Expose fee notional and source metadata for callers.
4. Let callers provide a conservative fallback floor when metadata is missing.
5. Reuse the same helper in:
   - `src/validation/feedback.py`
   - `src/validation/forecast_eval.py`
   - `src/forecast/scorecards.py`
   - `src/live/polymarket_submitter.py`

## Non-goals

- No realized-PnL / resolution-model split yet.
- No storage schema widening unless strictly necessary.
- No new venue adapter work.
- No maker/rebate logic; this slice remains taker-first and fail-closed.

## Planned code changes

### 1. Shared fee helper
- Extend `src/clients/polymarket_constraints.py` with a fee-quote helper that returns:
  - base fee rate bps
  - effective fee burden bps at a given price
  - fee notional for a given notional
  - source label (`market_info`, `fallback_floor`, etc.)
- Add light order-book helpers only if needed for marketable buy detection.

### 2. Feedback summary
- Replace `_markout_bps(..., fee_bps)` with shared fee-quote usage.
- Build a current-row lookup that can read `taker_base_fee` from scanned rows by market/token.
- Keep a conservative fallback floor for rows whose fee metadata is absent.

### 3. Forecast evaluation and scorecards
- Allow `evaluate_forecast_model()` to use current scan rows / market fee metadata when available.
- Thread the same context through `build_forecast_scorecards()` so scorecards and standalone forecast eval do not drift.
- Keep the existing fallback floor parameter for missing metadata.

### 4. Live submitter fee buffer
- Carry `taker_base_fee` from runtime scan metadata into the execution request/payload.
- Detect when a buy limit is marketable against the current order book.
- Require collateral to cover `notional + taker_fee_notional` for marketable buys.
- Leave non-marketable / resting buys unchanged except for conservative fallback handling.

### 5. Documentation
- Update `docs/runbooks/mvp-ops.md` with the new fee contract.
- Add execution evidence back into appendix/supplement docs once the slice lands.

## TDD plan

### RED tests to add first
- `tests/clients/test_polymarket_constraints.py`
  - shared fee helper uses dynamic fee curve instead of flat bps.
- `tests/validation/test_feedback.py`
  - feedback summary uses scanned-row taker fee metadata.
- `tests/validation/test_forecast_eval.py`
  - forecast eval uses market-specific costs when current scan rows are supplied.
- `tests/live/test_polymarket_submitter.py`
  - marketable buy balance check includes fee buffer.
  - non-marketable buy does not require the marketable fee buffer.

### Then GREEN
- Implement the minimum helper and thread it through callers.
- Run targeted tests after each slice.
- Finish with repo policy validation.

## Validation

Targeted:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/clients/test_polymarket_constraints.py tests/validation/test_feedback.py tests/validation/test_forecast_eval.py tests/live/test_polymarket_submitter.py`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/forecast/test_scorecards.py tests/test_run_cycle.py`

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

## Blockers

Stop and report if:
- current runtime rows do not reliably carry `taker_base_fee` for live-eligible paths,
- submitter marketability cannot be inferred safely from the CLOB book payload shape,
- scorecards cannot consume market-specific fee context without a broader refactor than this slice justifies.

## Implementation evidence

Landed on `PR #15` after this preflight:

- `src/clients/polymarket_constraints.py` now owns the shared taker-fee quote helper plus marketable-limit detection.
- `src/validation/feedback.py` now reads scanned-row fee metadata and subtracts venue-faithful taker costs from markout instead of a universal flat fee.
- `src/validation/forecast_eval.py` and `src/forecast/scorecards.py` now accept current scan rows so evaluation uses market-specific fee curves when that context exists.
- `src/live/polymarket_submitter.py` now fee-buffers marketable buy collateral checks; `src/live/polymarket_executor.py` and `src/run_cycle.py` propagate `taker_base_fee` from runtime scan metadata into the submit path.
- `src/sim/fill_simulator.py` now reuses the same fee helper, preserving the existing structural fallback label while removing duplicate fee math.
