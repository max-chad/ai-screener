# External analytical review synthesis plan

> **For Hermes:** implement this on `bot/276792-scan-volume-recovery-plan-recover` and push back to `origin/bot/276792-scan-volume-recovery-plan`. Treat `docs/reviews/2026-04-23-external-analytical-review-extract.md` as source material that must not lose any thesis. Keep execution fail-closed until the live stack is materially upgraded.

## Goal

Turn the uploaded external analytical review into an actionable umbrella roadmap for `ai-screener` that preserves every substantive thesis: keep the real research edge, fix the execution gap, harden live safety, migrate off legacy venue integration, and split honest model targets from markout-driven convenience metrics.

## Architecture

The review’s central diagnosis is that the repo is already a credible **research engine** but not yet a credible **execution engine**. The plan therefore keeps the structural/semantic brain intact and sequences the work in five lanes: (1) venue compatibility and trust baseline, (2) venue-faithful execution control plane, (3) structural-edge monetization, (4) honest feedback/model targets, and (5) risk/observability/performance cleanup. Existing narrow plans such as the faithful execution-cost slice and the scan-volume/shadow-recovery slice remain valid, but are absorbed here as sub-slices of a broader remediation program.

## Tech stack

- Python runtime in `/opt/repos/ai-screener`
- Polymarket CLOB integration (current legacy path, target V2 SDK path)
- Existing `src/live/*`, `src/strategies/*`, `src/forecast/*`, `src/validation/*`
- Existing OpenClaw validation scripts: `./scripts/lint.sh`, `./scripts/test.sh`, `./scripts/build.sh`

---

## Source material

Primary extracted review:
- `docs/reviews/2026-04-23-external-analytical-review-extract.md`

Appendix / second-part extracted review:
- `docs/reviews/2026-04-23-external-analytical-review-appendix-extract.md`

Existing repo plans explicitly folded into this umbrella plan:
- `docs/plans/2026-04-23-faithful-execution-cost-model-plan.md`
- `docs/plans/2026-04-23-scan-volume-shadow-recovery-plan.md`
- `docs/plans/2026-04-23-wave6-runtime-promotion-plan.md`
- `docs/plans/2026-04-23-external-review-appendix-supplement-plan.md`

## Central diagnosis from the review

The review makes five high-confidence claims that should drive implementation order:

1. The strongest real edge already exists in the codebase, mainly in structural arbitrage / logical inconsistency detection and semantic/rules risk awareness.
2. That edge is not being monetized, because the best structural rows are still `monitor_only` and the live path is single-leg and midpoint-default.
3. The model/feedback layer is too markout-driven and not honest enough about fill-adjusted realized PnL or eventual market resolution accuracy.
4. The live stack is missing core venue discipline: V2 compatibility, order lifecycle state, cancel/replace, WS market data, WS user channel, heartbeat, inventory/risk controls, and high-signal live observability.
5. The repo’s operational and architectural risk is now dominated by the gap `research stack >> execution stack`.

## What must be preserved, not broken

The review is critical, but it is also explicit about what is already valuable. Do not regress these assets while implementing the roadmap:

- structural arbitrage / logical inconsistency detection
- executable structural screening and fill simulation
- semantic/rules divergence and resolution-risk awareness
- conservative fail-closed live posture until the live stack is actually ready
- rich offline observability already present in structural/forecast artifacts

## Thesis coverage matrix

Every substantive review thesis is mapped below so the synthesis plan does not quietly drop anything.

| Review thesis | Plan response |
| --- | --- |
| Strong structural research layer is the main intellectual capital | Preserve as first-class edge source; promote it into executable strategies rather than replacing it with simpler heuristics |
| Executable structural screening is already better than naive theoretical pricing | Keep and extend the existing fill simulator; use it as the source of truth for promotion and execution planning |
| Semantic/rules risk awareness is valuable | Preserve and push into live-risk / promotion decisions rather than treating it as offline-only decoration |
| Current forecasting is closer to markout overlay than true probability modeling | Split `execution alpha` from `probability alpha`; separate realized-PnL feedback from eventual-resolution modeling |
| Best structural opportunities are locked in `monitor_only` | Build a dedicated structural execution path with multi-leg planning, sequencing, hedging, and unwind logic |
| Live heuristics are weaker than the structural edge | Rewire promotion and live routing so structural viability and executable edge can drive trading eligibility |
| Feedback loop is optimized to markout rather than monetizable PnL | Rebuild labels and validation targets around fill-adjusted realized PnL and separate resolution labels |
| Structural sizing exists but is not used live | Carry `recommended_notional`, leg budgets, and leg assumptions into the execution planner |
| Live execution is single-leg only | Add a multi-leg execution planner and state model before allowing structural live trading |
| Midpoint-rounded GTC default is weak and dangerous | Replace default price/TIF selection with book-aware, edge-aware, regime-aware execution planning |
| No cancel/replace, WS, heartbeat, or open-order ledger | Build an order manager / lifecycle state machine with WS market + WS user data and heartbeat watchdog |
| Live risk layer is nearly decorative | Build real live risk controls: stale data, duplicate orders, inventory, event/family exposure, regime windows |
| Reconcile exists without finality-safe state | Introduce explicit order/trade lifecycle states and only book realized outcomes on confirmed terminal states |
| Live-path tests are failing and nongermetic | Fix hermeticity first and drive the dangerous live path back to 100% green |
| Legacy SDK and manual auth are migration risks | Migrate to CLOB V2 / current SDK and remove bespoke signing/auth from the critical path |
| Market data path is too REST-centric | Move live market data to WS, keep REST for cold start and reconciliation |
| Bundle summary has first-token bias | Separate primary-token snapshots from aggregate bundle truth and stop leaking first-token bias downstream |
| Subset enumeration can blow up combinatorially | Add pruning / caps / dominance filters / branch-and-bound in structural enumeration |
| Live observability is missing key metrics | Add order-age, stale-quote age, open-order counts, duplicate-attempt counts, reconcile lag, fill finality lag, cancel latency, heartbeat staleness, realized-vs-expected edge |
| Scan coverage / quiet-cycle diagnosis is weak | Fold the existing scan-volume/shadow-recovery work into the observability baseline so quiet cycles are explainable from artifacts alone |
| Near-term manual checks are required before trusting live | Preserve the review’s manual verification list as explicit acceptance checks between phases |

## Appendix deltas from the second analytical document

The appendix does not change the umbrella diagnosis, but it sharpens four implementation constraints that now need to be explicit in planning:

1. **Batch-mode ≠ event-driven microstructure engine.** A 5-minute timer plus sequential REST market collection cannot honestly support latency-sensitive families like `orderbook_imbalance_reversion` or `liquidity_vacuum_dislocation` as live alpha sources.
2. **Current resting-order support is not operational maker support.** Until WS market data, WS user state, heartbeat, cancel/replace, and an open-order ledger exist together, the current `GTC` path should be treated as incomplete infrastructure rather than a usable maker strategy.
3. **Fee realism is a cross-path integrity requirement.** The appendix reinforces that optimistic flat-fee assumptions can poison feedback, forecast acceptance, and live buy sizing, not only structural simulation.
4. **CLOB migration is calendar-bound.** The appendix records a dated cutover window (`2026-04-28 ~11:00 UTC`) with pUSD collateral migration and open-order wipe expectations, so migration work must stay on the critical path.

These appendix deltas are expanded operationally in:
- `docs/plans/2026-04-23-external-review-appendix-supplement-plan.md`
- `docs/plans/2026-04-23-clob-v2-compat-audit-plan.md`

## Prioritized workstreams

### Workstream 0 — trust baseline and venue compatibility

**Why first:** the review’s P0 is right: if the venue path is drifting under migration and the live test suite is not hermetic, every deeper execution upgrade sits on sand.

**Files:**
- Modify: `pyproject.toml`
- Modify: `src/live/polymarket_submitter.py`
- Modify: `src/live/polymarket_executor.py`
- Modify: `src/clients/polymarket_client.py`
- Create/Modify as needed for V2 integration: `src/live/polymarket_v2_submitter.py`, `src/clients/polymarket_v2_client.py`
- Test: `tests/live/test_polymarket_submitter.py`
- Test: `tests/live/test_polymarket_executor.py`
- Test: `tests/clients/test_polymarket_client.py`

**Objectives:**
1. Verify current CLOB API compatibility against V2 expectations.
2. Remove non-hermetic runtime imports from business logic.
3. Restore dangerous-path tests to fully green.
4. Remove the legacy-auth single point of failure from the long-term critical path.

**Review theses covered:**
- legacy SDK / manual auth risk
- failing live tests
- immediate P0 roadmap items
- manual check 9.5 (current CLOB compatibility)

### Workstream 1 — venue-faithful single-leg execution control plane

**Why second:** even before multi-leg structural trading, the existing single-leg live path must stop acting like a midpoint-based suggestion engine.

**Files:**
- Modify: `src/live/polymarket_submitter.py`
- Modify: `src/live/polymarket_executor.py`
- Modify: `src/live/safe_adapter.py`
- Create: `src/live/execution_planner.py`
- Create: `src/live/order_manager.py`
- Create: `src/live/order_state_machine.py`
- Create: `src/live/ws_market_data.py`
- Create: `src/live/ws_user_channel.py`
- Create: `src/live/heartbeat_watchdog.py`
- Test: `tests/live/test_polymarket_submitter.py`
- Test: `tests/live/test_polymarket_executor.py`
- Create/Test: `tests/live/test_execution_planner.py`
- Create/Test: `tests/live/test_order_manager.py`

**Objectives:**
1. Replace midpoint-default pricing with best-bid/ask/depth-aware pricing.
2. Support strategy-aware TIF / order styles (`post-only`, `GTD`, `FAK`, `FOK`, taker path vs maker path).
3. Build cancel/replace and cancel-all discipline.
4. Track open orders, fill progression, and terminal states explicitly.
5. Move live market/user state to WS-driven operation, leaving REST for cold start and reconciliation.
6. Add heartbeat-aware stale-order hygiene.

**Review theses covered:**
- midpoint-rounded default is dangerous
- no cancel/replace / WS / heartbeat / open-order ledger
- reconcile without finality-safe state
- REST-centric market data path
- manual checks 9.2 / 9.3 / 9.4
- P0/P1 roadmap items around midpoint removal, WS, lifecycle, cancel/replace

### Workstream 2 — real live risk manager and live observability

**Why third:** after the live control plane exists, the system needs discipline to avoid turning better execution into faster mistakes.

**Files:**
- Modify: `src/live/safe_adapter.py`
- Modify: `src/run_cycle.py`
- Modify: `src/storage.py` only if artifact/journal schema widening becomes truly necessary
- Create: `src/live/risk_manager.py`
- Create: `src/live/exposure_tracker.py`
- Test: `tests/agents/test_coordinator_safety.py`
- Create/Test: `tests/live/test_risk_manager.py`
- Modify: `tests/test_run_cycle.py`

**Objectives:**
1. Add stale-data checks, duplicate-order blocks, quote-age limits, and exposure checks.
2. Add per-event, per-family, inventory, and correlated-exposure controls.
3. Add no-trade windows / regime-aware live blocks where appropriate.
4. Add observability for live order age, reconcile lag, fill finality lag, heartbeat staleness, realized-vs-expected edge, duplicate submits, cancel latency, and open-order counts.
5. Fold the existing scan-volume/shadow-recovery observability slice into this baseline so quiet cycles become diagnosable from artifacts alone.

**Review theses covered:**
- current live risk layer is too thin
- live observability debt
- P0 item “no real submit without stale/duplicate/exposure checks”
- scan-volume / quiet-cycle diagnosis continuity from current branch work

### Workstream 3 — monetize the structural edge

**Why fourth:** the review’s strongest point is that the best edge is already found but not traded. This is the highest-upside work, but it should land only after the execution/risk substrate is trustworthy.

**Files:**
- Modify: `src/strategies/structural_monitor.py`
- Modify: `src/strategies/structural_arb_monitor.py`
- Modify: `src/agents/validation_agent.py`
- Modify: `src/agents/coordinator.py`
- Modify: `src/run_cycle.py`
- Create: `src/live/structural_execution_planner.py`
- Create: `src/live/multi_leg_executor.py`
- Create: `src/live/unwind_policy.py`
- Test: `tests/strategies/test_structural_monitor.py`
- Test: `tests/strategies/test_structural_arb_monitor.py`
- Test: `tests/agents/test_validation_agent.py`
- Test: `tests/test_run_cycle.py`
- Create/Test: `tests/live/test_structural_execution_planner.py`
- Create/Test: `tests/live/test_multi_leg_executor.py`

**Objectives:**
1. Stop treating the best structural rows as permanently `monitor_only`.
2. Create an executable strategy class for structural opportunities.
3. Carry `recommended_notional`, leg budgets, executable edge, viability reasons, and leg assumptions into the live planner.
4. Add multi-leg sequencing, hedge ordering, partial-fill handling, and fail-safe unwind.
5. Make promotion logic fill-aware and structural-viability-aware, not just heuristic-family-score aware.

**Review theses covered:**
- best edge found but not traded
- live heuristics weaker than structural edge
- structural sizing not used live
- live executor single-leg only
- top opportunity #1 and #5 in the review’s roadmap
- manual check 9.1 (structural rows remain monitor-only)
- PnL leakage 10.1 and 10.2

### Workstream 4 — separate honest model targets from convenient markout overlays

**Why fifth:** once the system can execute more honestly, its feedback loop must also become more honest.

**Files:**
- Modify: `src/forecast/labels.py`
- Modify: `src/forecast/hybrid_model.py`
- Modify: `src/validation/feedback.py`
- Modify: `src/validation/forecast_eval.py`
- Modify: `src/run_cycle.py`
- Create if needed: `src/forecast/execution_labels.py`, `src/forecast/resolution_labels.py`
- Test: `tests/test_run_cycle.py`
- Create/Modify: `tests/forecast/*`
- Create/Modify: `tests/validation/*`

**Objectives:**
1. Split `execution alpha` targets from `probability alpha` targets.
2. Train / evaluate one family of signals on realized fill-adjusted PnL.
3. Train / evaluate genuine probability components on eventual market resolution rather than future reference-price drift.
4. Demote markout overlays from “probability” language where that label is dishonest.
5. Ensure promotion and feedback loops stop rewarding signals that move `reference_price` but do not survive venue-faithful execution.

**Review theses covered:**
- forecasting is really markout overlay
- model optimized to markout instead of monetizable PnL
- model/probability terminology debt
- top opportunity #4
- PnL leakage 10.3

### Workstream 5 — data model cleanup and combinatorics control

**Why sixth:** these are not the top PnL levers, but the review is right that they will become meaningful as the system scales.

**Files:**
- Modify: `src/ingest/polymarket_ingestor.py`
- Modify: `src/signals/scenario_parser.py`
- Modify: `src/signals/features.py`
- Modify: `src/strategies/structural_monitor.py`
- Test: `tests/ingest/test_polymarket_ingestor.py`
- Test: `tests/signals/test_scenario_parser.py`
- Test: `tests/strategies/test_structural_monitor.py`

**Objectives:**
1. Remove first-token bias by separating primary-token snapshots from market/bundle aggregates.
2. Add pruning / caps / dominance filters / branch-and-bound to structural subset enumeration.
3. Keep cycle latency stable as market clusters grow.

**Review theses covered:**
- bundle first-token bias
- subset enumeration combinatorics
- scan/cycle latency concerns

## Sequenced delivery plan

### Phase A — P0 immediate gates

1. CLOB V2 compatibility audit and migration design.
2. Restore live-path tests to fully green and hermetic.
3. Remove midpoint-default real-submit behavior or make it impossible to use silently.
4. Block real submit unless stale-data / duplicate-order / exposure controls are present.

### Phase B — P1 execution discipline

1. WS market data + WS user channel + heartbeat watchdog.
2. Order lifecycle state machine.
3. Cancel/replace + cancel-all.
4. Inventory / event / family limits.
5. Carry structural `recommended_notional` into execution planning.

### Phase C — P2 real edge monetization

1. Executable structural multi-leg strategy.
2. Fill-aware promotion logic.
3. Realized-PnL feedback loop.
4. Separate true probability model from markout model.
5. Reward-aware maker logic only after taker/multi-leg plumbing is trustworthy.

## Manual verification checklist preserved from the review

Before any serious live usage beyond tiny dry-run canaries, explicitly verify:

1. Structural opportunities with the highest executable edge are still or are no longer `monitor_only`, depending on the phase goal.
2. Actual live submit prices are book-aware and not midpoint-default.
3. Open orders are tracked as live state, not inferred by hope.
4. After reconnect / timeout / network flap, the system can answer exactly which orders are live, partial, matched, cancelled, or dead.
5. The current venue path is still compatible with the real CLOB API / V2 migration target.

## Validation commands

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

Likely targeted loops by workstream:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_polymarket_submitter.py tests/live/test_polymarket_executor.py`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/strategies/test_structural_monitor.py tests/strategies/test_structural_arb_monitor.py`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/agents/test_validation_agent.py tests/agents/test_coordinator_safety.py tests/test_run_cycle.py`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/ingest/test_polymarket_ingestor.py tests/signals/test_scenario_parser.py tests/signals/test_scanner.py`
- plus any new `tests/live/test_order_manager.py`, `tests/live/test_execution_planner.py`, `tests/live/test_multi_leg_executor.py`, `tests/live/test_risk_manager.py`, `tests/forecast/*`, `tests/validation/*`

## Blocker criteria

Stop and report immediately if any of these turns out true:

- CLOB V2 migration cannot be isolated without a much broader runtime contract break than expected.
- The live venue does not provide enough state to build reliable lifecycle/finality tracking without invasive architectural change.
- Structural multi-leg execution would require latent inventory/netting assumptions the current repo cannot represent safely.
- Honest realized-PnL / resolution labels require data the current storage/journal model does not yet capture.
- Observability or state-machine changes widen persistence schemas enough to justify a dedicated migration plan.

## Immediate next execution order

1. Start with Workstream 0: V2 compatibility + live-test hermeticity + midpoint-default removal from the dangerous path.
2. Then build Workstream 1: WS/order-manager/lifecycle/cancel discipline.
3. Then add Workstream 2: real live risk manager + live observability + scan-volume diagnostics.
4. Only after that open Workstream 3: executable structural multi-leg trading.
5. After execution realism exists, do Workstream 4: honest realized-PnL / resolution feedback split.
6. Land Workstream 5 cleanup in parallel or after the main execution path is stable.

## Expected outcome if the plan succeeds

If this roadmap is executed faithfully, the repo should stop being “a smart research engine with a weak live tail” and become a system where:

- the best structural/semantic edge is actually tradeable,
- execution quality is venue-aware instead of midpoint-default,
- live state is observable and reconcilable,
- risk limits are real rather than decorative,
- model feedback is tied to realized monetization and true resolution quality,
- and the V2 migration risk is removed before it turns into a production outage.
