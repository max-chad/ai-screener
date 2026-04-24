# External analytical review appendix supplement plan

> **For Hermes:** treat this as part 2 of the external review package. Implement on a recovery branch tracking `origin/bot/276792-scan-volume-recovery-plan` (current session: `bot/276792-scan-volume-recovery-plan-recover2`) and push back to the existing PR branch. Preserve fail-closed live behavior. Use this supplement to sharpen priorities and fill thesis gaps from the appendix; do **not** reopen already-landed P0 fixes unless new evidence shows a regression.

## Goal

Absorb the second analytical document into the repo roadmap without losing any thesis, while updating the immediate execution order around four newly explicit realities:

1. `ai-screener` is still a **batch screener with a canary submitter**, not an HFT/event-driven engine.
2. Several current live families use **microstructure language that the 5-minute batch architecture cannot honestly support**.
3. The current resting-order path should be treated as **operationally unsupported** until WS/user-channel/heartbeat/order-manager infrastructure exists.
4. Venue-faithful **fee realism** and the **2026-04-28 CLOB cutover** are hard blockers, not nice-to-have cleanup.

## Architecture

The first external review already diagnosed `research stack >> execution stack`. The appendix does not overturn that diagnosis; it sharpens it into a more concrete runtime contract:

- keep the strong structural/semantic research engine,
- stop pretending the batch canary is a microstructure engine,
- stop treating the current resting-order path as a viable maker strategy,
- push fee realism through every path that currently manufactures optimistic alpha,
- finish the venue-migration seam before the dated cutover window arrives.

This supplement therefore adds a **Phase A0 truth-in-advertising layer** ahead of the broader Workstream 1 / Workstream 2 build-out from the umbrella plan.

## Phase A0 checkpoint on PR #15

The four immediate appendix-driven honesty gates are now represented on the active recovery branch / `PR #15`:

- **A0.1 landed** — batch/live-canary microstructure families are fail-closed with `family_batch_live_ineligible`.
- **A0.2 landed** — real resting-order mode is blocked with `resting_order_mode_unsupported` until lifecycle substrate exists.
- **A0.3 landed** — feedback, forecast eval/scorecards, and marketable buy balance checks now share venue-faithful taker-fee math instead of flat universal fees.
- **A0.4 landed** — the cutover-specific checklist for the 2026-04-28 CLOB change is documented.

That means the next frontier is no longer “tell the truth about current batch/live capabilities”; it is **Phase A1 substrate work** (target adapter + WS/user/order-lifecycle plumbing).

## Phase A1 checkpoint on PR #15

**Checkpoint status:** Phase A1 substrate work is closed for planning purposes at `08701de` plus this follow-up checkpoint. The current probe state remains `mode=legacy_only`, `stage=runtime_control_plane_seeded`, `operationally_ready=false`, with blockers `compatibility_mode_legacy_only` and `legacy_transport_active`. This is an auditable substrate checkpoint only, not cutover readiness and not permission to enable real submit.

Six bounded substrate seam increments are now landed on the branch:

- executor defaults through an explicit adapter factory,
- `legacy` remains the only default operational mode,
- `target` exists as a protocol-valid seam instead of a docs-only future idea,
- legacy submitter/reconciler override paths are wrapped through a legacy adapter instead of bypassing the seam inside `execute_live_order()`,
- the legacy manual REST/auth/signing contract now lives in `src/live/polymarket_legacy_transport.py` instead of being owned inline by `polymarket_submitter.py`,
- the capability probe separates compatibility mode from substrate readiness,
- bounded target submit/reconcile exists through the SDK client path behind an explicit runtime opt-in,
- bounded target cancel/cancel_all/heartbeat exists through the SDK client path as well,
- and `src/live/order_manager.py`, `src/live/ws_user_channel.py`, `src/live/heartbeat_watchdog.py`, `src/live/ws_market_data.py`, and `src/live/order_state_machine.py` now seed an actual bounded control-plane substrate: open-order ledger / terminal-state / cancel-request tracking, typed user-event parsing with sequence/activity tracking, heartbeat sent/ack/activity classification, top-of-book market-data state, and guarded lifecycle transitions.

That is still **not** post-cutover readiness. It means future migration/lifecycle work can target the adapter seam directly, while the probe now narrows the remaining explicit blockers to legacy compatibility mode plus active legacy transport. The next plan wave moves to artifact-only scan-volume observability before any runtime-policy relaxation.

## Source material

Primary first-part review extract:
- `docs/reviews/2026-04-23-external-analytical-review-extract.md`

Appendix / second-part review extract:
- `docs/reviews/2026-04-23-external-analytical-review-appendix-extract.md`

Existing plans this supplement refines:
- `docs/plans/2026-04-23-external-review-synthesis-plan.md`
- `docs/plans/2026-04-23-scan-volume-shadow-recovery-plan.md`
- `docs/plans/2026-04-23-faithful-execution-cost-model-plan.md`
- `docs/plans/2026-04-23-clob-v2-compat-audit-plan.md`

## Fact correction that must be preserved

The appendix corrects one timing detail from the earlier review package:

- **CLOB V2 cutover is scheduled for 2026-04-28 around 11:00 UTC**.
- After go-live, **backward compatibility is not expected**.
- **Collateral changes to pUSD**.
- **Open orders are expected to be wiped during cutover**.

So the migration risk is not hypothetical and not already historical; it is a near-dated operational deadline.

## What already landed in PR #15 and should not be re-planned as undone

The appendix repeats several concerns that were already converted into code on this branch. Keep them in the roadmap as completed evidence, not as still-open P0s.

| Appendix concern | Current branch evidence | Status |
| --- | --- | --- |
| Real submit must fail closed without explicit `limit_price` | `f70befa` (`fix: fail closed without explicit live limit price`) | Landed |
| Fake/injected client path must not require runtime `py_clob_client.clob_types` imports | `1b78bb0` (`fix: decouple fake-client balance checks from clob types`) | Landed |
| Real submit must not proceed without readiness checks | `30b5d36` + `6a1e05d` (`fail closed without live readiness checks`, `use market snapshots for live freshness`) | Landed |
| Legacy/CLOB migration risk needs an explicit seam | `2cfd4d3`, `05b7752`, `dd09455` (audit plan, capability probe, adapter seam) | Started / in progress |

## Appendix delta matrix

These are the appendix theses that materially sharpen the roadmap beyond the first review.

| Appendix thesis | Why it matters | Plan response |
| --- | --- | --- |
| The repo is a batch screener, not an HFT engine | Prevents category error: a 5-minute timer plus sequential REST sweeps cannot honestly monetize fast microstructure edges | Add a batch-mode family-eligibility slice that disables or monitor-caps microstructure families in batch/live-canary until an event-driven WS engine exists |
| The current resting-order path is operationally broken without WS/user state/heartbeat/cancel discipline | Prevents fake maker assumptions and duplicate-exposure accidents | Treat resting-order mode as unsupported until order manager + WS + heartbeat are real; do not count GTC/GTD support alone as execution readiness |
| Flat `4 bps` cost assumptions create fake alpha | Prevents feedback / forecast / buy-precheck optimism that survives only on paper | Elevate the faithful-cost helper from structural-simulator work to a cross-path requirement for `feedback.py`, `forecast_eval.py`, `polymarket_submitter.py`, and later `risk_manager.py` |
| V2 cutover has a dated deadline and order wipe | Converts migration work from “important” into calendar-bound execution work | Add a cutover-specific checklist and deadline-aware acceptance gate to the migration plan |
| Structural edge still is not monetized live | Confirms the original central diagnosis still stands after all appendix details | Keep structural multi-leg execution as the highest-upside post-substrate workstream |
| First-token bundle bias still exists | Confirms data-model cleanup remains relevant once live substrate is trustworthy | Keep the Workstream 5 cleanup in scope |

## New Phase A0 — truth-in-advertising gates before deeper execution work

### A0.1 — batch/live-canary family eligibility gate

**Why now:** the appendix is right that several families are logically incompatible with a 5-minute batch loop and heavy REST collection. Until a separate event-driven engine exists, the system should stop implying that these are live-tradable latency edges.

**Files:**
- Modify: `src/run_cycle.py`
- Modify: `src/signals/hypothesis_engine.py` only if the cleanest family metadata hook lives there
- Modify: `docs/runbooks/mvp-ops.md`
- Test: `tests/test_run_cycle.py`

**Families called out by the appendix:**
- `spread_dislocation_mean_reversion`
- `orderbook_imbalance_reversion`
- `liquidity_vacuum_dislocation`
- `momentum_exhaustion_reversal`

**Objectives:**
1. In batch/live-canary mode, these families must not quietly reach real-submit eligibility.
2. Prefer an explicit runtime block / monitor-cap with artifact counters over silent disappearance.
3. Preserve them for offline research if desired, but label them as **event-driven-only** until a WS engine exists.

### A0.2 — resting-order/maker-path prohibition until lifecycle infrastructure exists

**Why now:** the appendix makes the missing order-state discipline painfully concrete. A nominal `GTC` ability is not an operational maker path.

**Files:**
- Modify: `src/live/polymarket_submitter.py`
- Modify: `src/live/polymarket_executor.py`
- Modify: `src/live/safe_adapter.py`
- Modify: `docs/runbooks/mvp-ops.md`
- Test: `tests/live/test_polymarket_submitter.py`
- Test: `tests/live/test_polymarket_executor.py`
- Test: `tests/live/test_safe_adapter.py`

**Objectives:**
1. Make the runtime contract explicit: no heartbeat/user-WS/open-order ledger means no trustworthy resting-order mode.
2. If the current runtime remains batch/live-canary, maker/resting behavior should stay blocked, unsupported, or clearly degraded-to-nonresting semantics.
3. Prevent future “we added heartbeat later” regressions from silently creating duplicate-order exposure without dedupe/cancel discipline.

**Checkpoint:** bounded target-adapter control-surface support and a seeded order-manager ledger can exist behind explicit runtime guardrails, but that still does not relax the resting-order fail-closed contract until websocket/user/heartbeat lifecycle infrastructure exists.

### A0.3 — cross-path fee realism rollout

**Why now:** the appendix upgrades fee realism from “execution polish” to “alpha-integrity blocker”.

**Files:**
- Modify: `src/validation/feedback.py`
- Modify: `src/validation/forecast_eval.py`
- Modify: `src/live/polymarket_submitter.py`
- Reuse/extend: `src/clients/polymarket_constraints.py`
- Later consumer: `src/live/risk_manager.py`
- Test: `tests/live/test_polymarket_submitter.py`
- Create/Modify: `tests/validation/*`

**Objectives:**
1. Replace flat `4 bps` assumptions with a venue-faithful helper shared across feedback, forecast-eval, and live buy pre-checks.
2. Include explicit fee buffering for marketable buys.
3. Keep cost semantics aligned between offline evaluation and live pre-submit checks.
4. Treat missing fee metadata fail-closed or conservatively, never optimistically.

**Relationship to existing plan:**
- `docs/plans/2026-04-23-faithful-execution-cost-model-plan.md` remains valid.
- The appendix broadens its priority and scope: this is no longer only a structural-simulator realism task; it is a cross-path integrity task.

### A0.4 — cutover-specific migration checklist

**Why now:** a dated venue cutover behaves like a deadline, not a background architecture wish.

**Files:**
- Modify: `docs/plans/2026-04-23-clob-v2-compat-audit-plan.md`
- Create: `docs/runbooks/2026-04-28-clob-cutover-checklist.md`
- Optionally modify: `docs/runbooks/mvp-ops.md`

**Objectives:**
1. Record the cutover date/time, pUSD collateral change, backward-compatibility warning, and order wipe assumption.
2. Define pre-cutover acceptance checks for the adapter seam.
3. Define what must be true before any real-submit can survive the cutover window.
4. Make “legacy-only mode” an explicit blocker, not a hidden runtime surprise.

## Updated overall sequencing

### Phase A0 — honesty gates

1. Batch-mode family eligibility gate for microstructure families.
2. Explicit prohibition/degradation of resting-order mode until order-manager + WS + heartbeat exist.
3. Cross-path fee realism rollout.
4. Cutover-specific migration checklist.

### Phase A1 — venue substrate

1. Finish the migration seam: isolate manual auth/signing behind the legacy adapter.
2. Add a target/V2 adapter spike.
3. Build WS market data + WS user channel + heartbeat watchdog.
4. Build order manager / lifecycle / cancel-replace / cancel-all.

### Phase B — live risk and explainability

1. Real risk manager and exposure tracker.
2. Scan-volume/shadow observability slices from the existing recovery plan.
3. Quote-age / duplicate-order / open-order / heartbeat / reconcile-lag telemetry.

### Phase C — monetize the best edge honestly

1. Structural multi-leg execution.
2. Fill-aware structural promotion.
3. Resolution-model vs execution-model split.

## Manual verification checklist preserved from the appendix

Before treating the live stack as more than a tiny canary:

1. Batch/live-canary no longer attempts to promote clearly microstructure-only families as if the loop were event-driven.
2. The runtime no longer implies a resting-maker path unless heartbeat + user state + dedupe/cancel discipline are actually present.
3. Fee-sensitive evaluation paths no longer subtract a flat `4 bps` where the venue fee curve would be materially higher.
4. The migration plan explicitly handles pUSD and the open-order wipe assumption for the 2026-04-28 cutover.
5. Structural rows are still blocked from live unless/until a real multi-leg executor exists.

## Validation commands

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

Likely targeted loops for appendix-driven follow-ups:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/test_run_cycle.py`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_polymarket_submitter.py tests/live/test_polymarket_executor.py tests/live/test_safe_adapter.py`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/validation/test_feedback.py tests/validation/test_forecast_eval.py`
- plus any new migration/checklist smoke tests added for the cutover runbook

## Blocker criteria

Stop and report if any of these is true:

- Disabling or monitor-capping batch-incompatible families would hide the majority of currently visible live activity without a credible substitute, meaning the repo is over-indexed on invalid family assumptions.
- Fee metadata or units cannot be normalized consistently enough to replace the flat `4 bps` assumptions without guesswork.
- The target/V2 adapter cannot represent the new collateral/auth/order flow behind the current seam.
- The current runtime contract cannot distinguish “research family still useful offline” from “family is eligible for batch live trading”.

## Immediate next execution order after this supplement

1. Land **A0.1** first: batch-mode family eligibility gate plus artifact counters.
2. In parallel or immediately after, widen the **fee-realism helper rollout** from structural simulation into feedback / forecast / submit pre-checks.
3. Keep the migration seam moving with a **cutover-specific checklist** and target-adapter spike.
4. Only after that, build the full WS/order-manager/lifecycle substrate.
5. Only after that, let structural multi-leg monetization become the dominant engineering focus.

## Expected outcome

If this supplement is executed faithfully, the roadmap becomes more honest in two ways at once:

- it stops claiming batch/live-canary can already trade latency-sensitive microstructure ideas or maintain real resting-maker behavior;
- and it stops measuring optimistic pseudo-alpha with flat fee assumptions while a dated venue cutover approaches.

That is the right setup for the next real milestone: an execution stack that is not only safer, but also honest about which edges are actually tradable on the current architecture.
