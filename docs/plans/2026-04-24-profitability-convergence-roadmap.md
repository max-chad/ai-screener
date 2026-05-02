# Profitability Convergence Implementation Plan

> **For Hermes:** Use `parallel-plan-runner` / `subagent-driven-development` for implementation passes. Keep every slice monitor-only or artifact-only until the explicit live-canary gates in this plan are satisfied. Do not enable real submit/cancel/replace behavior from this plan alone.

**Goal:** Turn `ai-screener` from a safe observability/control substrate into an evidence-driven trading system with a measurable, repeatable positive expected value after execution costs.

**Architecture:** Build the missing proof chain as deterministic telemetry first: candidate -> simulated executable fill -> shadow PnL -> family profitability scorecard -> calibrated EV diagnostics -> tiny gated live canary. Runtime decisions, live submits, policy gates, and adapter defaults remain unchanged until repeated artifacts prove the change is justified.

**Tech Stack / Existing Anchors:** Python, pytest, JSONL storage, cycle artifacts, `src/run_cycle.py`, `src/storage.py`, `src/reporting/cycle_artifacts.py`, `src/sim/fill_simulator.py`, `src/validation/*`, `src/forecast/scorecards.py`, existing OpenClaw PR workflow.

---

## Current context

The current PR branch is:

```text
bot/276792-scan-volume-recovery-plan
```

Current PR #15 is a scan-volume / shadow-recovery substrate PR. It has landed useful diagnostic pieces:

- usable scan coverage telemetry;
- shadow counterfactuals;
- offline artifact rollups;
- per-candidate evidence;
- multi-cycle candidate degradation stability rollups.

Latest fresh dry-run evidence was healthy as a scanner/control-plane check:

```text
scanned_hypotheses=124
promoted=37
monitored=12
rejected=75
executor_dry_run=true
executions_submitted=0
```

But it is **not yet profitability proof**. Current readiness remains explicitly false:

```text
mode=legacy_only
stage=runtime_control_plane_seeded
operationally_ready=False
blockers=('compatibility_mode_legacy_only', 'legacy_transport_active')
```

This plan defines the next evidence-first workstream after PR #15: prove or disprove whether any candidate families have repeatable net edge after realistic execution costs.

---

## Non-goals

- No live-submit enablement in these telemetry slices.
- No relaxation of forecast shadow gates without repeated counterfactual evidence.
- No threshold retuning based on a 3-cycle window.
- No broad model rewrite before shadow PnL proves where value exists.
- No pretending that `promoted` count equals profit.
- No use of secrets in docs, artifacts, or plans.

---

## Profitability proof chain

The system should not be treated as economically ready until it can prove this chain:

```text
candidate signal
  -> realistic executable entry/fill
  -> positive markout / settlement outcome
  -> positive net PnL after fee/spread/slippage/adverse-selection assumptions
  -> stable by family/market cluster over repeated windows
  -> bounded drawdown under sizing rules
  -> live execution divergence remains acceptable
```

Everything below is ordered to build that proof chain without changing live behavior prematurely.

---

## 2026-05-01 active profitability TODO

**Current honest status:** PR #18 has moved the system from generic observe telemetry toward a monetization evidence layer: candidate/shadow evidence includes identifiers, focused subsegments are ranked, probability-feature collection can be queued by `token_id`/`condition_id`, and the current observe evidence points first at `family:momentum_exhaustion_reversal`. This is still not live-trading proof.

**Immediate operator/development queue:**

1. **Harden after-cost EV diagnostics for focused rows.** Make every probability EV row explicit about fee, spread/slippage, adverse-selection allowance, break-even probability, and net EV after costs. Keep this compare-only and artifact/reporting-only.
2. **Prioritize `family:momentum_exhaustion_reversal`.** Treat it as the first P1 paper/observe candidate family; rank subsegments by best 30m net markout, probability availability, identifier coverage, and after-cost EV.
3. **Collect probability features only for focused rows.** Use doc-aligned public Polymarket endpoints (`/prices-history`, `/book`, `/clob-markets/{condition_id}`, Data API trades) for queued P1/P2 rows. Do not collect broad market data just because it is available.
4. **Reject weak families aggressively.** Keep `orderbook_imbalance_reversion`, `spread_dislocation_mean_reversion`, and `liquidity_vacuum_dislocation` out of primary monetization focus unless fresh evidence overturns the current sink/deprioritize labels.
5. **Require out-of-sample stability.** A paper segment cannot advance unless positive net EV survives repeated windows, cost assumptions, drawdown proxy, and capacity checks.
6. **Tiny live canary remains blocked.** No live-submit, threshold relaxation, adapter/risk/readiness changes, or allowlist promotion until the gates in Phase 7 are satisfied from artifacts.

**Current coding checkpoint:** PR #18 now has the first three evidence gates implemented in reporting-only form: focused expected-value diagnostics expose explicit fee/spread/adverse-selection costs, total probability cost, break-even probability, probability margin, and not-for-runtime-policy flags; the operator report emits advisory out-of-sample/window stability diagnostics so a family cannot advance from one good latest window alone; and focused fill/capacity diagnostics now surface requested-vs-executable notional, depth utilization, spread, weak-liquidity blockers, and missing-input labels without touching runtime policy.

**Next coding slice:** deepen fill realism from aggregate diagnostics into repeated-window capacity evidence: spread persistence by window, capacity p10/notional floors for intended tiny canary sizing, and adverse-selection stress. Keep this report/offline-only until stability, probability, EV, and capacity gates all pass.

---

# Phase 0 — canonical roadmap checkpoint

**Status:** completed by this docs checkpoint once the file is committed to `docs/plans/2026-04-24-profitability-convergence-roadmap.md`. Future implementation should start at Phase 1 unless the roadmap itself needs revision.

## Task 0.1: Promote this roadmap into canonical repo docs

**Objective:** Make the profitability workstream visible in the repo so future sessions know what we are doing and what not to do.

**Files:**

- Create: `docs/plans/2026-04-24-profitability-convergence-roadmap.md`
- Modify if needed: `docs/runbooks/mvp-ops.md`

**Steps:**

1. Copy this plan into `docs/plans/2026-04-24-profitability-convergence-roadmap.md`.
2. Add a short pointer from `docs/runbooks/mvp-ops.md` to the roadmap.
3. Do not change runtime code in this task.
4. Validate docs-only diff:

```bash
git diff --check
```

5. Commit as a docs checkpoint:

```bash
git add docs/plans/2026-04-24-profitability-convergence-roadmap.md docs/runbooks/mvp-ops.md
git commit -m "docs: add profitability convergence roadmap"
```

**Exit criteria:** The canonical docs explain that the next economic proof layer is shadow PnL / family profitability, not live-submit enablement.

---

# Phase 1 — shadow trade / entry-edge ledger, monitor-only

## Why first

This is the highest-leverage missing layer. Phase 1 is deliberately an entry-edge ledger first; Phase 2 adds markout/outcome feedback before anyone may call it realized paper PnL. Without this ledger, we cannot distinguish between:

- a scanner that finds many candidates;
- a strategy that actually makes money after costs.

## Task 1.1: Add deterministic shadow trade data model

**Objective:** Define a pure-data observation model for hypothetical trades derived from existing decisions/candidate evidence.

**Files:**

- Create: `src/validation/shadow_pnl.py`
- Create: `tests/validation/test_shadow_pnl.py`

**Data model fields:**

Recommended first-pass dataclasses:

```python
@dataclass(frozen=True, slots=True)
class ShadowTradeInput:
    cycle_id: int
    candidate_key: str
    hypothesis_id: str
    market_id: str
    token_id: str
    family: str
    trade_side: str
    decision: str
    validation_score: float
    adjusted_score: float
    reference_price: float
    requested_notional: float
    structural_pair_id: str = ""
    structural_pair_executable_edge_bps: float = 0.0
    structural_pair_recommended_notional: float = 0.0
    structural_leg_fill_assumptions: str = ""

@dataclass(frozen=True, slots=True)
class ShadowTradeObservation:
    cycle_id: int
    candidate_key: str
    market_id: str
    token_id: str
    family: str
    trade_side: str
    observation_status: str
    entry_price: float | None
    simulated_fill_price: float | None
    requested_notional: float
    executable_notional: float
    fee_notional: float
    spread_slippage_bps: float
    executable_edge_bps: float
    net_entry_edge_bps: float
    blocked_reasons: tuple[str, ...]
```

**Tests:**

Add RED tests for:

- promoted candidate with valid reference price creates an observation;
- missing trade side fails closed with `observation_status="blocked"`;
- missing/zero reference price fails closed;
- structural candidate uses already exported structural execution fields when present;
- observation serialization is deterministic and JSON-safe.

**Verification:**

```bash
PATH=/opt/repos/ai-screener/.venv/bin:$PATH python -m pytest tests/validation/test_shadow_pnl.py -q
```

**Live behavior:** unchanged.

---

## Task 1.2: Build shadow observations from decision journal entries

**Objective:** Convert existing `DecisionJournalEntry` rows into shadow trade observations without changing storage schema yet.

**Files:**

- Modify: `src/validation/shadow_pnl.py`
- Modify: `tests/validation/test_shadow_pnl.py`
- Read-only reference: `src/storage.py`

**Behavior:**

Implement a function like:

```python
def build_shadow_trade_observations(
    entries: Sequence[DecisionJournalEntry],
    *,
    default_requested_notional: float,
    include_decisions: set[str] = {"promote", "monitor"},
) -> list[ShadowTradeObservation]:
    ...
```

Rules:

- include `promote` and optionally `monitor`; exclude `reject` by default unless explicitly requested for diagnostics;
- fail closed when `trade_side`, `token_id`, `market_id`, or price is missing;
- use `structural_pair_recommended_notional` when positive, otherwise bounded default notional;
- never infer a real fill from missing data;
- no network calls.

**Tests:**

- promoted and monitored entries are included;
- rejects are excluded by default;
- bounded default notional is applied;
- structural recommended notional overrides default only when positive;
- bad entries produce blocked observations, not crashes.

**Verification:**

```bash
PATH=/opt/repos/ai-screener/.venv/bin:$PATH python -m pytest tests/validation/test_shadow_pnl.py -q
```

**Implementation checkpoint — 2026-04-24:** Tasks 1.1 and 1.2 are implemented as a pure validation module in `src/validation/shadow_pnl.py`, with tests in `tests/validation/test_shadow_pnl.py`. This checkpoint only creates deterministic in-memory observations and a builder from `DecisionJournalEntry`; it does not add storage persistence, `run_cycle` wiring, artifact summaries, live-submit behavior, or policy changes.

---

## Task 1.3: Persist shadow trade observations as a separate JSONL stream

**Objective:** Store shadow observations separately from the existing decision journal so old readers stay compatible.

**Files:**

- Modify: `src/storage.py`
- Modify: `tests/test_storage_jsonl.py`
- Modify if needed: `tests/test_storage.py`

**Storage shape:**

Add optional methods:

```python
def save_shadow_trade_observations(self, rows: list[ShadowTradeObservation]) -> None: ...
def list_shadow_trade_observations(self, cycle_id: int | None = None) -> list[ShadowTradeObservation]: ...
```

Recommended file:

```text
shadow_trade_observations.jsonl
```

**Tests:**

- JSONL append/read roundtrip;
- old decision journal still reads correctly;
- filtering by `cycle_id` works;
- missing file returns empty list;
- unknown future fields are ignored safely if compatible with existing storage style.

**Verification:**

```bash
PATH=/opt/repos/ai-screener/.venv/bin:$PATH python -m pytest tests/test_storage_jsonl.py tests/test_storage.py -q
```

---

## Task 1.4: Wire shadow observations into `run_cycle` artifacts

**Objective:** Emit shadow PnL observation summaries in cycle artifacts without changing decisions.

**Files:**

- Modify: `src/run_cycle.py`
- Modify: `tests/test_run_cycle.py`
- Modify if needed: `src/reporting/cycle_artifacts.py`
- Modify if needed: `tests/reporting/test_cycle_artifacts.py`

**Artifact fields:**

Add summary fields like:

```text
shadow_pnl_observation_count
shadow_pnl_trade_candidate_count
shadow_pnl_blocked_count
shadow_pnl_blocked_reason_counts
shadow_pnl_total_requested_notional
shadow_pnl_total_executable_notional
shadow_pnl_mean_executable_edge_bps
shadow_pnl_mean_net_entry_edge_bps
shadow_pnl_by_family
```

If per-candidate rows are too large for cycle artifacts, store full rows in JSONL and put only bounded top-N samples in artifacts.

**Tests:**

- `run_single_cycle()` summary includes fields;
- artifact JSON mirrors summary;
- `executions_submitted` remains `0` in dry-run test fixture;
- no live adapter defaults change;
- bad/missing entries produce blocked reason counts.

**Verification:**

```bash
PATH=/opt/repos/ai-screener/.venv/bin:$PATH python -m pytest tests/test_run_cycle.py tests/reporting/test_cycle_artifacts.py -q
```

---

## Task 1.5: Add offline shadow ledger rollup CLI/report

**Objective:** Let operators aggregate shadow observations over many cycles and answer “did this family make money on paper after entry costs?”

**Files:**

- Modify or create: `src/reporting/shadow_pnl_artifacts.py`
- Create: `tests/reporting/test_shadow_pnl_artifacts.py`
- Modify: `docs/runbooks/mvp-ops.md`

**Rollup output:**

```text
selected_cycle_ids
shadow_observation_count
trade_candidate_count
blocked_count
blocked_reason_counts
family_rollups[]
market_rollups[]
entry_edge_distribution
capacity_summary
thin_evidence_families[]
```

**Verification:**

```bash
PATH=/opt/repos/ai-screener/.venv/bin:$PATH python -m pytest tests/reporting/test_shadow_pnl_artifacts.py -q
```

**Implementation checkpoint — 2026-04-24:** Tasks 1.3, 1.4, and 1.5 are implemented as a monitor-only artifact/storage/reporting slice. `JsonlStorage` now appends full rows to `shadow_trade_observations.jsonl`; `run_cycle` persists per-cycle observations and emits bounded `shadow_pnl_*` summary fields; `src/reporting/shadow_pnl_artifacts.py` rolls up shadow entry-edge observations by cycle/family/market. This checkpoint still changes no scanner thresholds, promotion policy, default adapter, submit/cancel behavior, or readiness state.

**Exit criteria for Phase 1:** We can run N dry-run cycles and produce deterministic family-level shadow entry-edge statistics, with no live behavior changes. These statistics are not profitability proof until Phase 2 markout/outcome fields are populated.

---

# Phase 2 — markout and outcome feedback

## Why second

Entry-edge telemetry is not enough. We need to know whether candidates move favorably after selection and eventually resolve profitably.

## Task 2.1: Add markout horizons to shadow observations

**Objective:** Track post-entry mark movement at fixed horizons using later observed prices/books when available.

**Files:**

- Modify: `src/validation/shadow_pnl.py`
- Modify: `src/storage.py`
- Modify: `tests/validation/test_shadow_pnl.py`
- Modify: `tests/test_storage_jsonl.py`

**Initial horizons:**

```text
5m
30m
2h
24h
```

**Fields:**

```text
markout_5m_bps
markout_30m_bps
markout_2h_bps
markout_24h_bps
markout_status_by_horizon
```

**Rules:**

- no markout if token/price unavailable;
- stale or missing observations stay `pending` / `missing`, not zero;
- direction-aware calculation: favorable move depends on side.

---

## Task 2.2: Add resolution outcome joiner

**Objective:** Join resolved markets back to shadow trades and compute final paper PnL when outcome is available.

**Files:**

- Create or modify: `src/validation/outcome_feedback.py`
- Create: `tests/validation/test_outcome_feedback.py`
- Modify if needed: `src/clients/polymarket_client.py`

**Fields:**

```text
resolution_status
resolution_price
resolved_win_loss
gross_resolution_pnl
net_resolution_pnl
outcome_source
outcome_checked_ts
```

**Rules:**

- fail closed on unresolved/ambiguous outcomes;
- never use future outcome in current-cycle decisions;
- outcome joiner is offline/reporting or post-cycle maintenance only.

---

## Task 2.3: Add markout/outcome rollup

**Objective:** Aggregate entry edge, markout, and resolved PnL by family/market/reason.

**Files:**

- Modify: `src/reporting/shadow_pnl_artifacts.py`
- Modify: `tests/reporting/test_shadow_pnl_artifacts.py`

**Output:**

```text
family
sample_count
resolved_count
pending_count
mean_entry_edge_bps
mean_markout_5m_bps
mean_markout_30m_bps
mean_markout_2h_bps
mean_net_resolution_pnl
median_net_resolution_pnl
win_rate
max_drawdown_proxy
```

**Implementation checkpoint — 2026-04-24:** Tasks 2.1, 2.2, and 2.3 now have a monitor-only/offline foundation. `ShadowTradeObservation` carries optional entry timestamp, fixed-horizon markout fields, horizon statuses, and optional outcome/PnL fields with backward-compatible defaults for old JSONL rows. Markouts select later prices only within a bounded horizon tolerance; stale or missing prices remain non-zero-safe statuses instead of being imputed as flat. `src/validation/outcome_feedback.py` joins explicit offline outcome records by market/token and fails closed on missing, unresolved, ambiguous, or invalid inputs. `src/reporting/shadow_pnl_artifacts.py` adds markout and outcome summaries plus family/market rollups, deduping append-only enriched rows by cycle/candidate identity and emitting per-horizon observed counts so pending/missing horizons are distinguishable from truly flat observed markouts. This checkpoint does not fetch outcomes from the network, rewrite historical ledgers, alter scanner thresholds, feed scoring/allowlists, change live submit/cancel behavior, change adapters, or update readiness.

**Exit criteria for Phase 2:** The system can answer whether promoted candidates had favorable markouts and eventual realized paper outcomes.

---

# Phase 3 — family profitability scorecards

## Why third

Sustainable profitability will probably come from a few narrow families, not from every promoted candidate. This phase creates the kill/watch/candidate-live decision surface.

## Task 3.1: Build family profitability scorecard module

**Objective:** Rank strategy families by net shadow performance and evidence quality.

**Files:**

- Create: `src/validation/profitability_scorecards.py`
- Create: `tests/validation/test_profitability_scorecards.py`

**Scorecard fields:**

```text
family
sample_count
resolved_count
entry_edge_mean_bps
markout_mean_bps_by_horizon
net_pnl_mean
net_pnl_median
win_rate
loss_rate
max_drawdown_proxy
capacity_mean_notional
capacity_p10_notional
evidence_quality_label
profitability_label
recommended_action
```

**Recommended labels:**

```text
insufficient_evidence
negative_edge_kill
noisy_monitor
positive_watch
candidate_live_canary
```

**Tests:**

- strong positive family becomes `candidate_live_canary` only with enough samples;
- thin positive family remains `insufficient_evidence`;
- negative family becomes `negative_edge_kill`;
- high variance family becomes `noisy_monitor`;
- deterministic sort/rank.

---

## Task 3.2: Wire scorecards into cycle artifact rollups

**Objective:** Make profitability status visible in existing operator rollups.

**Files:**

- Modify: `src/reporting/cycle_artifacts.py` or `src/reporting/shadow_pnl_artifacts.py`
- Modify: `tests/reporting/test_cycle_artifacts.py` or `tests/reporting/test_shadow_pnl_artifacts.py`
- Modify: `docs/runbooks/mvp-ops.md`

**Artifact fields:**

```text
family_profitability_scorecards
candidate_live_canary_families
negative_edge_kill_families
insufficient_evidence_families
```

**Important:** These are advisory-only fields. They must not change scanner decisions in this phase.

---

## Task 3.3: Add canonical evidence gates for moving a family forward

**Objective:** Define concrete thresholds for when a family may move from monitor-only to tiny live canary.

**Files:**

- Modify: `docs/runbooks/mvp-ops.md`
- Modify: `docs/plans/2026-04-24-profitability-convergence-roadmap.md` once canonicalized

**Initial gates:**

A family can be considered for tiny live canary only if all are true:

```text
min_shadow_trade_candidates >= 100
min_resolved_or_markout_samples >= 50
mean_net_shadow_pnl > 0
median_net_shadow_pnl >= 0
lower_confidence_bound_net_pnl >= 0 under the documented confidence method
max_drawdown_proxy within risk cap
capacity_p10_notional >= intended_live_order_size
no unresolved readiness blockers for live path
```

**Exit criteria for Phase 3:** We have an explicit allowlist/kill/watch table derived from evidence, not vibes.

**Implementation checkpoint — 2026-04-24:** Tasks 3.1, 3.2, and 3.3 now have an offline/reporting-only first implementation. `src/validation/profitability_scorecards.py` builds deterministic family scorecards from deduped `ShadowTradeObservation` rows, preserving missing/pending outcomes and stale/unobserved markouts as non-samples instead of zero PnL. The scorecards emit sample and resolved counts, per-horizon observed markout counts, entry-edge/PnL summaries, conservative normal lower confidence bounds, capacity p10, drawdown proxy, gate results/failures, evidence labels, profitability labels, and explicit advisory-only flags. `normal_lcb_v1` requires at least two resolved PnL samples before the LCB gate can pass, so markout-only evidence plus one resolved winner cannot clear canary gates. `src/reporting/shadow_pnl_artifacts.py` exposes the scorecards and family buckets in shadow rollups only; the default live-readiness gate remains blocked by `live_readiness_not_evaluated`, so `candidate_live_canary` appears only when an operator/test explicitly clears readiness blockers. This checkpoint does not alter scanner decisions, promotion thresholds, allowlists, adapters, submit/cancel/replace behavior, runtime readiness, or any live policy.

**Confidence method:** the first implementation uses `normal_lcb_v1`, a deterministic conservative normal-approximation lower confidence bound, and records the method/version in artifacts. Any exception must be a reviewed docs commit that names the family, sample size, reason for the exception, and the extra live-canary cap reduction; no informal operator override is allowed.

---

# Phase 4 — EV-based promotion diagnostics, compare-only

## Why fourth

Current promotion is score/gate based. Profitability needs expected value after costs. This phase compares current decisions to an EV policy without changing live behavior.

## Task 4.1: Add candidate EV diagnostics

**Objective:** Compute expected value after costs for every candidate where inputs are available.

**Files:**

- Create or modify: `src/validation/expected_value.py`
- Create: `tests/validation/test_expected_value.py`
- Modify: `src/run_cycle.py`
- Modify: `tests/test_run_cycle.py`

**Fields:**

```text
market_price
model_probability
probability_edge
expected_gross_edge_bps
expected_fee_bps
expected_spread_slippage_bps
expected_adverse_selection_bps
expected_net_edge_bps
break_even_probability
expected_value_status
```

**Rules:**

- if no calibrated probability exists, status is `missing_probability`, not fake EV;
- structural-only candidates can use structural executable edge, but must be labeled separately;
- no threshold changes in this slice.

---

## Task 4.2: Add compare-only EV promotion counterfactual

**Objective:** Show how current promoted candidates differ from an EV-positive candidate set.

**Files:**

- Modify: `src/run_cycle.py`
- Modify: `src/reporting/cycle_artifacts.py`
- Modify: `tests/test_run_cycle.py`
- Modify: `tests/reporting/test_cycle_artifacts.py`

**Artifact fields:**

```text
ev_counterfactual_current_promotes
ev_counterfactual_ev_positive_candidates
ev_counterfactual_overlap_count
ev_counterfactual_current_promoted_ev_negative_count
ev_counterfactual_ev_positive_not_promoted_count
ev_counterfactual_family_counts
```

**Exit criteria for Phase 4:** Operators can see whether the current promotion policy aligns with net EV, before any policy change.

---

# Phase 5 — calibration and forecast alpha proof

## Why fifth

Forecast must prove it improves economics, not just act as a conservative safety filter.

## Task 5.1: Add forecast-vs-market calibration report

**Objective:** Compare forecast probabilities to market-implied probabilities and realized outcomes by family/horizon.

**Files:**

- Modify: `src/validation/calibration.py`
- Modify: `src/validation/forecast_eval.py`
- Modify: `src/forecast/scorecards.py`
- Modify: `tests/validation/test_calibration.py`
- Modify: `tests/validation/test_forecast_eval.py`
- Modify: `tests/forecast/test_scorecards.py`

**Metrics:**

```text
market_baseline_brier
hybrid_model_brier
brier_improvement
log_loss_improvement
calibration_bucket_count
accepted_vs_rejected_pnl_delta
family_horizon_calibration_label
```

**Rules:**

- separate by family and forecast horizon;
- use recent-vs-full-history diagnostics;
- thin windows remain neutral/insufficient.

---

## Task 5.2: Add forecast-policy PnL counterfactual

**Objective:** Measure whether forecast acceptance improves shadow PnL selection.

**Files:**

- Modify: `src/validation/profitability_scorecards.py`
- Modify: `tests/validation/test_profitability_scorecards.py`
- Modify: `src/reporting/shadow_pnl_artifacts.py`

**Counterfactuals:**

```text
current_policy_shadow_pnl
no_forecast_gate_shadow_pnl
family_only_forecast_gate_shadow_pnl
market_prior_only_shadow_pnl
hybrid_forecast_shadow_pnl
```

**Exit criteria for Phase 5:** We know whether forecast is alpha-positive, merely risk-reducing, or harmful by family/horizon.

---

# Phase 6 — execution/live readiness closure

## Why sixth

Even proven shadow edge can be destroyed by broken live execution. This phase resolves engineering readiness blockers separately from economic proof.

## Task 6.1: Close legacy transport / compatibility blockers

**Objective:** Move capability mode from `legacy_only` toward the target adapter/control-plane path without changing strategy aggressiveness. Readiness remains false until capability probes and adapter wiring prove the target path is safe.

**Relevant existing files:**

- `src/live/polymarket_adapter_factory.py`
- `src/live/polymarket_target_adapter.py`
- `src/live/polymarket_legacy_transport.py`
- `src/live/runtime_control_plane.py`
- `src/live/polymarket_capability_probe.py`
- `tests/live/test_polymarket_adapter_factory.py`
- `tests/live/test_polymarket_target_adapter.py`
- `tests/live/test_polymarket_capability_probe.py`

**Rules:**

- do not flip readiness flags directly;
- readiness must become true only when capability probes and adapter wiring prove it;
- keep `AI_SCREENER_EXECUTOR_DRY_RUN=true` until live-canary gates are satisfied.

---

## Task 6.2: Reconcile live execution lifecycle controls

**Objective:** Ensure any future live order has safe state tracking, heartbeat, cancel/reconcile, and caps.

**Relevant existing files:**

- `src/live/order_manager.py`
- `src/live/order_state_machine.py`
- `src/live/heartbeat_watchdog.py`
- `src/live/ws_user_channel.py`
- `tests/live/test_order_manager.py`
- `tests/live/test_order_state_machine.py`
- `tests/live/test_heartbeat_watchdog.py`
- `tests/live/test_ws_user_channel.py`

**Required checks:**

```text
pre-submit cap check
post-submit order id capture
fill/partial-fill reconciliation
cancel on stale/heartbeat failure
position/inventory awareness
kill switch
```

**Exit criteria for Phase 6:** Runtime can pass readiness probes without legacy blockers, still with dry-run enabled.

---

# Phase 7 — tiny live canary, only after evidence gates

## Entry gates

Do not start this phase unless all are true:

```text
operationally_ready=True
executor dry-run smoke has passed on current branch
one or more families are candidate_live_canary by Phase 3 scorecard
EV counterfactual confirms positive net EV for those families
forecast counterfactual does not show harmful selection for those families
execution simulator confirms capacity at intended order size
manual preflight confirms caps and funded/funder setup
```

## Task 7.1: Create live canary allowlist package

**Objective:** Restrict tiny live testing to one proven family/market class.

**Files:**

- Modify: `deploy/scripts/live-canary-preflight.sh`
- Modify: `docs/runbooks/mvp-ops.md`
- Modify if needed: `src/run_cycle.py`

**Caps:**

Start with something like:

```text
max_order_notional <= 1.00
max_live_submits_per_cycle <= 1
max_live_notional_per_cycle <= 1.00
allowlisted_family_count = 1
```

Exact values must be confirmed at implementation time.

---

## Task 7.2: Run live canary with shadow comparison still active

**Objective:** Compare live fills against shadow expected fills and detect live/paper divergence.

**Artifacts:**

```text
live_submit_count
live_fill_count
live_avg_fill_price
shadow_expected_fill_price
live_vs_shadow_slippage_bps
live_vs_shadow_pnl_delta
canary_guard_tripped
```

**Stop conditions:**

```text
guard trip
unexpected live submit count
missing order reconciliation
live slippage above cap
negative live-vs-shadow divergence repeated
manual operator stop
```

**Exit criteria for Phase 7:** Tiny live canary either validates paper assumptions or produces a kill/rollback reason. No scale-up without evidence.

---

# Validation policy for every implementation slice

Run targeted tests first, then repo checks:

```bash
PATH=/opt/repos/ai-screener/.venv/bin:$PATH python -m pytest <targeted tests> -q
PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh
PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh
PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh
git diff --check
```

For runtime/dry-run evidence slices, also run a bounded dry-run observe window and strict rollup before changing policy:

```bash
set -a
source /etc/ai-screener/runner.env
set +a
export AI_SCREENER_EXECUTOR_DRY_RUN=true
# use bounded market limit / temp artifact root for observe windows
```

Never preserve credential values in logs, docs, commits, or final reports.

---

# Suggested immediate execution order

If implementing after this plan, do not jump to live. The next three useful commits should be:

1. `docs: add profitability convergence roadmap`
2. `feat: add shadow pnl observation model`
3. `feat: persist and report shadow pnl observations`

Only after those land and generate enough dry-run evidence should we consider:

4. `feat: add family profitability scorecards`
5. `feat: add ev promotion counterfactuals`
6. `feat: add calibration and forecast-policy pnl counterfactuals`
7. readiness closure work while still dry-run only
8. tiny live-canary preparation only after all evidence/readiness gates pass

---

# Definition of done for “we know what we are doing”

The repo should make these answers obvious from docs and artifacts:

1. Which strategy families are profitable on paper after costs?
2. Which families are noisy or negative and should be killed/monitor-only?
3. Does forecast improve economic selection or only block risk?
4. Does the predicted edge survive executable fill assumptions?
5. How much notional can actually be deployed before edge/capacity collapses?
6. What exact gate must pass before any tiny live canary?
7. What exact condition stops live canary immediately?

Until those are answerable from artifacts, the system is a research/control substrate, not a proven profitable trader.
