# MVP Operations Runbook

## Single command simulation run
Use this command exactly (kept in sync with tests/e2e/test_pipeline_e2e.py):

`PYTHONPATH=. python -c "import json; from src.agents.coordinator import Coordinator; from src.agents.discovery_agent import DiscoveryAgent, Hypothesis; from src.agents.governance import GovernancePolicy; from src.agents.validation_agent import ValidationAgent, ValidationPolicy; from src.live.safe_adapter import LiveSafetyConfig; from src.storage import InMemoryStorage; seed=(Hypothesis(hypothesis_id='h1', title='Smoke', rationale='E2E smoke', confidence=0.9, metadata={'market_id':'m-safe','order_notional':'25','family':'mean_reversion'}),); storage=InMemoryStorage(); record=Coordinator(discovery_agent=DiscoveryAgent(seed_hypotheses=seed), validation_agent=ValidationAgent(policy=ValidationPolicy()), governance_policy=GovernancePolicy(), live_safety_config=LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=('m-safe',), max_order_notional=100.0), storage=storage).run_cycle(cycle_id=1, drift_metrics={'baseline_edge_bps':20,'realized_edge_bps':18,'baseline_fill_rate':0.8,'realized_fill_rate':0.79,'baseline_volatility':0.3,'realized_volatility':0.31}); print(json.dumps({'cycle_id': record.cycle_id, 'decisions': len(record.decisions), 'governance_decisions': len(record.governance_decisions), 'live_allowed': sum(1 for d in record.live_decisions if d.allowed), 'regime_state': record.regime_decision.state if record.regime_decision else 'unknown', 'decision_traces': len(record.decision_traces), 'trace_has_market': bool(record.decision_traces and record.decision_traces[0].market_id), 'confidence_multiplier': record.decision_traces[0].confidence_multiplier if record.decision_traces else 0.0, 'journal_entries': len(storage.list_decision_journal())}))"`

Expected:
- cycle_id == 1
- decisions > 0
- governance_decisions > 0
- regime_state in {ok, monitor, halt}
- decision_traces == decisions
- trace_has_market == true
- confidence_multiplier in (0, 1]
- journal_entries == decisions

## Health checks
- `pytest -q`
- verify smoke command exits 0 and returns JSON
- verify final hardening pack exits 0:
  - `pytest tests/agents/test_coordinator_wave3.py tests/live/test_safe_adapter.py tests/validation/test_drift_detector.py -q`

## Final pre-live checklist (must pass)
- Live adapter fail-closed invariants:
  - `enabled=true` and `kill_switch=false`
  - market in allowlist
  - `order_notional` finite and within `(0, max_order_notional]`
- Coordinator invariants:
  - `decision_traces == proposed hypotheses` even if validator returns partial output
  - missing validator rows are converted to `reject` with reason `validation_missing`
- Drift invariants:
  - zero/near-zero baselines with non-zero observed metrics are treated as drift (not silently ignored)
- Reporting invariants:
  - daily report includes `window_comparison` (when cycle windows are provided)
  - daily report includes ranked `degradation_triggers` from journal reasons (excluding `ok`)

## Profitability convergence roadmap
- Canonical roadmap: `docs/plans/2026-04-24-profitability-convergence-roadmap.md`.
- Treat current scan-volume/shadow work as observability substrate, not profitability proof.
- The next economic proof layer is monitor-only shadow PnL / family profitability scorecards / EV diagnostics. Do not enable real submit/cancel/replace from promoted counts alone.
- Shadow entry-edge observations are written to `/var/lib/ai-screener/shadow_trade_observations.jsonl`; roll them up without side effects via `PATH=/opt/ai-screener/.venv/bin:$PATH python /opt/ai-screener/src/reporting/shadow_pnl_artifacts.py /var/lib/ai-screener --latest-n 20 --indent 2`.
- Phase 2 markout/outcome feedback remains offline/reporting-only: fixed-horizon markouts and explicit outcome joins may enrich shadow observations or rollups, but missing/pending/stale horizons are not zero PnL, append-only enriched rows are deduped by cycle/candidate identity in reporting, and this data must not feed scanner thresholds, allowlists, readiness, or live submit/cancel/replace.
- Phase 3 family profitability scorecards are also offline/reporting-only: `src/reporting/shadow_pnl_artifacts.py` now emits `family_profitability_scorecards`, `candidate_live_canary_families`, `negative_edge_kill_families`, and insufficient/noisy/watch buckets from deduped shadow observations. `normal_lcb_v1` requires at least two resolved PnL samples before the LCB gate can pass; markout-only evidence plus one resolved winner is not enough. Default scorecard readiness is blocked by `live_readiness_not_evaluated`; do not treat a canary label as trade permission unless the canonical gates, runtime readiness probe, and separate operator-reviewed live policy all clear.
- Treat the `shadow_pnl_*` cycle fields and shadow ledger rollup as entry-edge/capacity/markout/outcome/profitability evidence only; they are not approval for live trading until later roadmap gates prove stable positive net performance after costs.
- A tiny live canary is only justified after the roadmap gates are satisfied: repeated positive net shadow evidence after costs, capacity at intended order size, forecast/EV diagnostics aligned, and runtime readiness no longer blocked by legacy transport / compatibility mode.

## Restart guidance
- restart process manager/systemd unit for ai-screener service
- rerun health checks above

## Log rotation and storage retention
- rotate app logs daily, keep 7 compressed files minimum
- prune simulation artifacts older than 14 days

## Wave #4 operations (calibration, stress, post-mortem)
- Calibration preview from journal:
  - `PYTHONPATH=. python -c "from src.agents.validation_agent import ValidationPolicy; from src.storage import InMemoryStorage; from src.validation.calibration import CalibrationConfig, calibrate_validation_policy; s=InMemoryStorage(); p=ValidationPolicy(); tuned, report = calibrate_validation_policy(entries=s.list_decision_journal(), current_policy=p, config=CalibrationConfig(min_samples=5)); print(tuned, report)"`
- Portfolio stress test preview:
  - `PYTHONPATH=. python -c "from src.reporting.metrics import HypothesisMetric; from src.sim.stress import StressScenario, run_portfolio_stress_test; rows=[HypothesisMetric('h1',0.9,0.9,'promote',0.08,'',market_id='m1',family='f1')]; print(run_portfolio_stress_test(allocations={'h1':50.0}, metrics=rows, scenarios=[StressScenario('shock', {'m1':-0.1})]))"`
- Post-mortem summary from decision journal:
  - `PYTHONPATH=. python -c "from src.reporting.post_mortem import summarize_decision_journal; from src.storage import InMemoryStorage; s=InMemoryStorage(); print(summarize_decision_journal(s.list_decision_journal()))"`

## Deployment-specific assumptions
Systemd unit names and log paths are deployment-specific examples.

## Phase-1 deployment quickstart (production paper mode)
1. Create service user and directories:
   - `sudo useradd --system --create-home --shell /usr/sbin/nologin ai-screener || true`
   - `sudo mkdir -p /opt/ai-screener /var/lib/ai-screener /etc/ai-screener`
   - `sudo chown -R ai-screener:ai-screener /opt/ai-screener /var/lib/ai-screener /etc/ai-screener`
2. Put systemd units from `deploy/systemd/` into `/etc/systemd/system/`.
3. Create `/etc/ai-screener/runner.env` (paper-safe defaults):
   - `AI_SCREENER_STORAGE_DIR=/var/lib/ai-screener`
   - `AI_SCREENER_ARTIFACTS_DIR=/var/lib/ai-screener/artifacts`
   - `AI_SCREENER_MARKET_LIMIT=50`
     - Interpreted as the target count for usable/bookable scan-input bundles, not as a guarantee that every discovered Gamma row reaches the scanner.
   - `AI_SCREENER_LIVE_ENABLED=false`
   - `AI_SCREENER_KILL_SWITCH=true`
   - `AI_SCREENER_MAX_ORDER_NOTIONAL=2`
   - `AI_SCREENER_ALLOWED_MARKETS=`
   - `AI_SCREENER_AUTO_ALLOWLIST_SIZE=0`
   - `AI_SCREENER_AUTO_ALLOWLIST_WINDOW_CYCLES=24`
   - `AI_SCREENER_AUTO_ALLOWLIST_MIN_BLOCK_COUNT=2`
   - `AI_SCREENER_AUTO_ALLOWLIST_TIE_EXTENSION_LIMIT=2`
   - `AI_SCREENER_AUTO_ALLOWLIST_NEAR_CUTOFF_DELTA=0`
   - `AI_SCREENER_AUTO_ALLOWLIST_NEAR_CUTOFF_LIMIT=0`
   - `AI_SCREENER_AUTO_ALLOWLIST_FAMILY_PRIORITY=` (optional comma-separated family filter, e.g. `momentum_exhaustion_reversal`)
   - `AI_SCREENER_DYNAMIC_ALLOWLIST_SIZE=0`
   - `AI_SCREENER_DYNAMIC_ALLOWLIST_MIN_SCORE=0.55`
   - `AI_SCREENER_FEEDBACK_MIN_SAMPLES=3`
   - `AI_SCREENER_FEEDBACK_FEE_BPS=4`
   - `AI_SCREENER_ALLOCATION_BANKROLL=10`
   - `AI_SCREENER_ALLOCATION_MAX_NOTIONAL_PER_MARKET=2`
   - `AI_SCREENER_ALLOCATION_MAX_NOTIONAL_PER_FAMILY=4`
   - `AI_SCREENER_ALLOCATION_CORRELATION_PENALTY=0.8`
   - `AI_SCREENER_ALLOCATION_CONFIDENCE_AWARE=true`
   - `AI_SCREENER_AUTO_CALIBRATION_EVERY_N_CYCLES=0`
   - `AI_SCREENER_AUTO_CALIBRATION_WINDOW_CYCLES=30`
   - `AI_SCREENER_CALIBRATION_TARGET_PROMOTE_RATE=0.08`
   - `AI_SCREENER_CALIBRATION_TOLERANCE=0.02`
   - `AI_SCREENER_CALIBRATION_THRESHOLD_STEP=0.02`
   - `AI_SCREENER_CALIBRATION_MIN_SAMPLES=50`
   - `AI_SCREENER_EXECUTION_MODE=paper`
   - `AI_SCREENER_EXECUTOR_DRY_RUN=true`
   - `AI_SCREENER_EXECUTION_MIN_ADJUSTED_SCORE=0.82`
   - `AI_SCREENER_EXECUTOR_ERROR_BURST_LIMIT=3`
   - `AI_SCREENER_EXECUTOR_ERROR_COOLDOWN_SECONDS=60`
   - `AI_SCREENER_EXECUTOR_FORCE_BLOCK=false`
   - `AI_SCREENER_EXECUTOR_MANUAL_RESET=false`
   - `AI_SCREENER_EXECUTOR_MAX_LIVE_SUBMITS_PER_CYCLE=3`
   - `AI_SCREENER_EXECUTOR_MAX_LIVE_NOTIONAL_PER_CYCLE=5`
   - `AI_SCREENER_CAPITAL_USD=100` (optional strict-cap profile for preflight)
   - `AI_SCREENER_MAX_ORDER_FRACTION=0.02` (optional; 2% of capital per order)
   - `AI_SCREENER_MAX_CYCLE_FRACTION=0.10` (optional; 10% of capital per cycle)
   - `AI_SCREENER_SUBMIT_MAX_ATTEMPTS=3`
   - `AI_SCREENER_SUBMIT_BACKOFF_SECONDS=0.1`
   - `AI_SCREENER_RECONCILE_MAX_ATTEMPTS=3`
   - `AI_SCREENER_RECONCILE_BACKOFF_SECONDS=0.1`
   - `POLYMARKET_API_KEY=***`
   - `POLYMARKET_PRIVATE_KEY=***`
   - `POLYMARKET_PASSPHRASE=***`
   - `POLYMARKET_L1_PRIVATE_KEY=***` (or `POLYMARKET_TRADER_PRIVATE_KEY=***`)
   - `POLY_ADDRESS=0x...` (must match the L1 private key signer)
   - `POLY_FUNDER_ADDRESS=0x...` (optional; required for proxy/funder split setups)
   - `POLYMARKET_SIGNATURE_TYPE=2` when signer != funder (keep `0` for pure EOA)

4. Reload and enable timer:
   - `sudo systemctl daemon-reload`
   - `sudo systemctl enable --now ai-screener-cycle.timer`
5. Verify:
   - `systemctl status ai-screener-cycle.timer`
   - `journalctl -u ai-screener-cycle.service -n 50 --no-pager`
   - check artifacts under `/var/lib/ai-screener/artifacts/cycle-*.json`
   - verify artifact fields: `execution_mode`, `effective_allowed_markets`, `configured_allowed_markets`, `auto_allowlist_markets`, `auto_allowlist_fail_closed`, `auto_allowlist_tie_extension_limit`, `auto_allowlist_near_cutoff_delta`, `auto_allowlist_near_cutoff_limit`, `dynamic_allowed_markets`, `dynamic_allowlist_fail_closed`, `allocated_notional_total`, `runtime_regime_metrics`, `runtime_drift_metrics`, `calibration_report`, `candidate_evidence_version`, `candidate_evidence_available`, `candidate_evidence_count`, `candidate_evidence_truncated`, `candidate_evidence`, `live_block_reason_counts`, `promoted_live_allow_rate`, `allowlist_block_market_counts`, `allowlist_block_top_markets`, `executor_max_live_submits_per_cycle`, `executor_max_live_notional_per_cycle`, `live_submit_attempts_in_cycle`, `live_submit_notional_attempted`, `executions_submitted`, `executions_dry_run`, `executions_blocked`, `executions_reconciled`, `executions_kill_switched`, `executions_force_blocked`, `executions_score_blocked`, `executions_allocation_blocked`, `executions_side_blocked`, `executions_cycle_cap_blocked`, `execution_reason_counts`, `execution_reason_side_counts`, `guard_tripped`, `guard_submit_error_streak`, `guard_reconcile_error_streak`, `regime_state`, `regime_reasons`, `regime_reason_counts`, `drift_reason_counts`
   - verify scan-volume proof fields: `discovery_usable_bundle_target`, `discovery_candidate_budget`, `discovery_candidate_rows_seen`, `discovery_duplicate_market_count`, `discovery_book_probe_attempts`, `discovery_usable_bundle_shortfall`, `discovery_budget_exhausted`, `discovery_exhaustion_reason_counts`
   - verify compare-only shadow counterfactual fields: `shadow_counterfactual_current_promotes`, `shadow_counterfactual_no_global_gate_promotes`, `shadow_counterfactual_recovered_promotions`, `shadow_counterfactual_recovered_family_counts`, `shadow_counterfactual_still_blocked_reason_counts`
   - optional offline rollup for the latest artifact window:
     ```bash
     PATH=/opt/repos/ai-screener/.venv/bin:$PATH python src/reporting/cycle_artifacts.py /var/lib/ai-screener/artifacts --latest-n 20 --indent 2
     ```
   - add `--strict-evidence` when the operator wants a non-zero exit status if the selected artifact window is missing required Slice 1-3 evidence, has invalid fields, duplicate cycle IDs, or skipped/malformed artifact files.
   - in the rollup, inspect `evidence_complete`, `missing_fields_by_cycle`, `invalid_fields_by_cycle`, `duplicate_cycle_ids`, `skipped_artifact_files`, `budget_exhausted_cycle_count`, `usable_shortfall_cycle_count`, `degradation_trigger_counts`, `candidate_degradation_drilldown`, merged blocker/count maps, and `quiet_cycle_driver_counts` before deciding whether a quiet cycle was caused by coverage shortfall, budget exhaustion, ambiguous duplicate token mapping (`duplicate_clob_token_ids`), invalid quote numbers (`invalid_quote_number:get_midpoint`, `invalid_quote_number:get_price`, `invalid_quote_number:get_spread`), one-sided/invalid book quotes (`one_sided_or_empty_book`, `crossed_book`, `invalid_book_price`, `invalid_book_size`, `invalid_executable_quote`), full-mode quote endpoint/schema failures (`endpoint_error:<endpoint>`, `schema_miss:<endpoint>`), drift throttling, monitor-only gates, score/threshold shortfall, compare-only global-shadow recovery candidates, family-level shadow blockers, missing/invalid artifact evidence, duplicate/skipped artifacts, or no promotions observed.
   - `candidate_degradation_drilldown` compares discovery/scanner/decision/journal outcome counts and parses degradation triggers into deterministic trigger-kind and `drift_throttle` buckets.
   - when selected artifacts contain valid `candidate_evidence`, it also reports `granularity=per_candidate`, escaped `v1` stable candidate keys, family/source/decision counts, per-candidate degradation reasons, promotion-block reasons, validation-overlay reasons, and `multi_cycle_degradation_analysis` for recurring exact candidate keys plus family/market degradation reasons across valid candidate-evidence cycles in the selected latest-N window.
   - historical mixed windows report `mixed_candidate_counts_and_per_candidate`; older windows without candidate evidence remain `candidate_counts_only` with `candidate_identity_available=false`, and mixed windows do not infer recurrence from legacy count-only artifacts.
   - if present candidate evidence has unsupported sentinels, count/truncation mismatches, duplicate candidate keys, or unstable/missing identity fields, it is reported in `invalid_fields_by_cycle` / `invalid_candidate_evidence_by_cycle` and `--strict-evidence` returns non-zero while preserving stdout JSON.
   - this command reads existing JSON artifacts only; it does not call the network, read env/runtime state, read storage journals, write artifacts, submit/cancel orders, change policy, or change/claim readiness. Readiness remains `legacy_only` / `runtime_control_plane_seeded` / `operationally_ready=false`; blockers remain `compatibility_mode_legacy_only` and `legacy_transport_active`.

### Wide observe-only evidence collector
Use `ai-screener-observe.timer` for autonomous marketwide evidence collection before any live/canary money path. It is intentionally separate from `ai-screener-cycle.timer`:
- `deploy/scripts/observe-only-cycle.sh` hard-overrides `/etc/ai-screener/runner.env` into safe observe mode: `AI_SCREENER_LIVE_ENABLED=false`, `AI_SCREENER_KILL_SWITCH=true`, `AI_SCREENER_EXECUTOR_DRY_RUN=true`, `AI_SCREENER_EXECUTION_MODE=paper`, `AI_SCREENER_EXECUTOR_FORCE_BLOCK=true`.
- the wrapper drops Polymarket credential/address env vars from the child process; public Gamma/CLOB observation does not need private trading credentials.
- artifacts are isolated under `/var/lib/ai-screener-observe/artifacts` by default.
- wide defaults are `AI_SCREENER_OBSERVE_MARKET_LIMIT=500`, `AI_SCREENER_OBSERVE_DISCOVERY_LIMIT=120000`, `AI_SCREENER_OBSERVE_BOOK_PROBE_LIMIT=500`; override only via `AI_SCREENER_OBSERVE_*`, not the live runner knobs.
- timer cadence is every 30 minutes with `Persistent=true`; long cycles should be allowed to finish rather than treated as failed smoke tests.

Install/verify:
```bash
sudo install -o root -g root -m 0644 deploy/systemd/ai-screener-observe.service /etc/systemd/system/ai-screener-observe.service
sudo install -o root -g root -m 0644 deploy/systemd/ai-screener-observe.timer /etc/systemd/system/ai-screener-observe.timer
sudo systemctl daemon-reload
/opt/ai-screener/deploy/scripts/observe-only-cycle.sh --preflight-only
sudo systemctl enable --now ai-screener-observe.timer
systemctl list-timers --all --no-pager | grep ai-screener-observe
journalctl -u ai-screener-observe.service -n 80 --no-pager
```

When reviewing observe artifacts, inspect the compare-only fields `forecast_gate_relaxation_*` alongside `advisory_forecast_probability_*`, `ev_counterfactual_*`, and `shadow_pnl_*`. `forecast_gate_relaxation_*` is a research diagnostic only; it must not be used as a live policy approval.

6. Preflight + one-shot canary smoke (before enabling timer in new env):
   - `bash deploy/scripts/live-canary-preflight.sh`
   - `bash deploy/scripts/live-canary-smoke.sh`
   - preflight validates env toggles, static allowlist vs dynamic/auto allowlist configuration, runtime risk caps (`AI_SCREENER_MAX_ORDER_NOTIONAL`, `AI_SCREENER_EXECUTOR_MAX_LIVE_SUBMITS_PER_CYCLE`, `AI_SCREENER_EXECUTOR_MAX_LIVE_NOTIONAL_PER_CYCLE`), target-runtime capability readiness when `AI_SCREENER_POLYMARKET_ENABLE_TARGET_ADAPTER_RUNTIME=true`, credential presence for real-submit mode, and network access to Gamma API.
   - optional strict-cap mode: set `AI_SCREENER_CAPITAL_USD` (+ optional `AI_SCREENER_MAX_ORDER_FRACTION`, `AI_SCREENER_MAX_CYCLE_FRACTION`) to fail preflight when per-order/per-cycle caps exceed your capital policy.
   - if you're running outside production networking and only want a local dry check: `AI_SCREENER_SKIP_NETWORK_CHECK=true bash deploy/scripts/live-canary-preflight.sh`
   - set `AI_SCREENER_PREFLIGHT_ARTIFACTS_DIR=/path/to/artifacts` (+ optional `AI_SCREENER_PREFLIGHT_ID`) to persist a secret-free `preflight-<id>.json` capability artifact with `schema_version=1`, advisory-only/runtime-policy flags, `mode`, `stage`, `target_adapter_runtime_enabled`, `operationally_ready`, and `blockers`; the artifact is written before any target-runtime capability failure is raised.
   - smoke now defaults `AI_SCREENER_PREFLIGHT_ARTIFACTS_DIR` to the smoke artifacts directory and `AI_SCREENER_PREFLIGHT_ID` to the cycle id, so every smoke produces and requires same-run preflight evidence unless the operator supplies an explicit `AI_SCREENER_REQUIRED_PREFLIGHT_ARTIFACT`.
   - set `AI_SCREENER_REQUIRED_PREFLIGHT_ARTIFACT=/path/to/preflight-<id>.json` on smoke to require a reviewed preflight artifact with schema `1`, advisory-only/not-runtime-policy flags, `operationally_ready=true`, list-shaped blockers, and agreement with cycle output on `target_adapter_runtime_enabled`.
   - smoke script runs one cycle with current env, checks required summary keys including `target_adapter_runtime_enabled`, verifies artifact creation, validates the preflight→cycle evidence chain, and writes an advisory-only `canary-evidence-<cycle_id>.json` manifest summarizing the validated preflight/cycle artifact paths and target-runtime gate. Set `AI_SCREENER_CANARY_EVIDENCE_MANIFEST=/path/to/canary-evidence.json` to choose the manifest path.
   - reporting utilities expose `load_canary_evidence_manifests(artifacts_dir, latest_n=...)` for loading only schema-valid advisory smoke evidence manifests; invalid, non-advisory, filename/cycle-id mismatched, or unvalidated manifests are ignored rather than promoted into operator evidence. The monetization operator report CLI loads these manifests automatically from the same artifacts directory and surfaces `canary_evidence_manifest_diagnostics`/markdown diagnostics as advisory-only handoff evidence, including cycle/manifest coverage gaps (`cycle_ids_without_canary_evidence_manifest`, `manifest_cycle_ids_without_loaded_cycle_artifact`) and whether the latest manifest matches the latest loaded cycle. Once at least one canary evidence manifest is present, coverage gaps make `development_status` mark `canary_evidence_manifest_coverage_gap` and set `next_engineering_slice=reconcile_canary_evidence_manifest_coverage` so operators fix evidence-chain continuity before reviewing canary readiness.
   - safety guard: if `AI_SCREENER_EXECUTOR_DRY_RUN=false`, smoke now refuses to run unless `AI_SCREENER_ALLOW_LIVE_SMOKE=true` is set explicitly. Use that override only for deliberate operator-supervised live testing.

Execution modes:
- `AI_SCREENER_EXECUTION_MODE=paper`: never submits orders.
- `AI_SCREENER_EXECUTION_MODE=live_canary` + `AI_SCREENER_EXECUTOR_DRY_RUN=true`: simulates submit path with safety checks.
- `AI_SCREENER_EXECUTION_MODE=live_canary` + `AI_SCREENER_EXECUTOR_DRY_RUN=false`: real-submit mode remains gated by live safety, resting-order lifecycle readiness, runtime-control-plane readiness, explicit target-adapter runtime opt-in, credentials, inventory/book checks, and submit caps. Do not run this until the live-canary gates are reviewed.
- Adapter seam: `AI_SCREENER_POLYMARKET_ADAPTER_KIND=target` is the default runtime adapter seam. `AI_SCREENER_POLYMARKET_ADAPTER_KIND=legacy` is retained as an explicit fallback selector but blocks real executor dispatch with `legacy_adapter_retired`. `TargetPolymarketAdapter` exposes bounded submit/reconcile/cancel/cancel_all/heartbeat support, but it still fails closed by default with `target_adapter_runtime_not_ready` unless `AI_SCREENER_POLYMARKET_ENABLE_TARGET_ADAPTER_RUNTIME=true` is set explicitly (or `run_cycle.py --enable-target-adapter-runtime` is used for bounded CLI preflight/smoke). That opt-in is a preflight/cutover gate, not permission to disable dry-run.
- Even when tests or bounded local tooling inject submitter/reconciler overrides, executor wraps them through an adapter seam instead of bypassing adapter selection inline; when an `OrderManager` or `RuntimeControlPlane` is supplied, executor can record submit/reconcile transitions into the injected state objects without changing the default dry-run posture.
- Legacy transport boundary: manual `POLY_*` signing headers, signed-body serialization, `POST /order`, and requester-based `GET /orders/{id}` reconcile calls now live in `src/live/polymarket_legacy_transport.py` instead of being owned inline by `polymarket_submitter.py`. The capability probe now reports the repo as `mode=target_ready` because the active factory/executor path is no longer legacy-active by default; the legacy transport module existing on disk is not itself active runtime transport.
- Capability probe contract: `probe_polymarket_capabilities()` reports compatibility `mode=target_ready`, readiness `stage=runtime_control_plane_seeded`, and `operationally_ready=false` by default with blocker `target_adapter_runtime_disabled`. The seeded control-plane evidence includes `user_channel_present=true`, `heartbeat_watchdog_present=true`, `ws_market_data_present=true`, `order_state_machine_present=true`, `runtime_control_plane_present=true`, `runtime_control_plane_wired=true`, cancel/replace guard evidence, reconnect reconciliation evidence, active-notional cap evidence, and `lifecycle_substrate_ready=true`. For dry-run preflight only, callers may pass `target_adapter_runtime_enabled=true` to the probe to verify that explicit target-runtime opt-in would clear the final readiness blocker without changing repo defaults or enabling real submit. If any other capability blocker remains while that opt-in is true, preflight fails even in dry-run; investigate the listed blockers before proceeding to smoke or any real-submit credential checks.
- Unsupported maker-path contract: do not treat `GTC` submit capability as proof of a safe resting-order runtime. Without lifecycle infrastructure, the batch canary must not place real resting orders or silently degrade into an unmanaged maker path.
- Error handling: submit/reconcile use separate retry/backoff policies, burst failures trip `execution_kill_switch_burst` until cooldown elapses, and guard telemetry exposes separate `guard_submit_error_streak` / `guard_reconcile_error_streak`.
- Live-safety gate: execution runs only for promoted hypotheses with `live_allowed=true`; hypotheses blocked by allowlist/kill-switch safety are skipped before executor calls.
- Batch/live-canary family gate: `spread_dislocation_mean_reversion`, `orderbook_imbalance_reversion`, `liquidity_vacuum_dislocation`, and `momentum_exhaustion_reversal` stay visible in scanner/offline research output, but `AI_SCREENER_EXECUTION_MODE=live_canary` treats them as batch-ineligible and fail-closes them with `family_batch_live_ineligible` before executor dispatch.
- Fee realism contract: feedback summaries, forecast eval/scorecards, and marketable buy balance checks now use the venue taker-fee curve (`effective fee bps ≈ taker_base_fee × (1 - price)`) when scan/runtime metadata carries `taker_base_fee`. `AI_SCREENER_FEEDBACK_FEE_BPS` remains a fallback floor for missing metadata; it is no longer treated as the universal fee for every market.
- Marketable buy collateral check: when a buy limit crosses the top ask, pre-submit collateral must cover `notional + taker_fee_notional`; non-marketable buys still require only the raw notional.
- Trade side is fail-closed at runtime: only `buy|sell` are accepted; unknown/missing values are blocked with `trade_side_invalid` and never sent to executor.
- `execution_reason_side_counts` buckets executor reasons by side for artifact analysis; invalid/missing directions appear under `unknown`.
- Dynamic allowlist: set `AI_SCREENER_DYNAMIC_ALLOWLIST_SIZE>0` to derive effective allowlisted markets from trailing paper outcomes; when `AI_SCREENER_ALLOWED_MARKETS` is also set, dynamic picks are intersected with the static list. If no dynamic candidates meet the threshold, runtime now fails closed instead of trading with an empty allowlist.
- Auto-allowlist refresh: set `AI_SCREENER_AUTO_ALLOWLIST_SIZE>0` to append up to N markets that were repeatedly `promote`-eligible but blocked by `live_reason=market_not_allowlisted` in recent cycles (`AI_SCREENER_AUTO_ALLOWLIST_WINDOW_CYCLES`, `AI_SCREENER_AUTO_ALLOWLIST_MIN_BLOCK_COUNT`). `AI_SCREENER_AUTO_ALLOWLIST_FAMILY_PRIORITY` is a ranking preference / tiebreaker (not a hard filter): preferred-family markets rank first when recurrence is similar, but non-priority families still backfill unused slots. `AI_SCREENER_AUTO_ALLOWLIST_TIE_EXTENSION_LIMIT` can include a small, bounded number of extra markets tied at the cutoff count to reduce tie-churn. If `AI_SCREENER_AUTO_ALLOWLIST_NEAR_CUTOFF_DELTA>0`, near-cutoff markets (within the configured count delta) can use any remaining tie-extension budget and/or a dedicated `AI_SCREENER_AUTO_ALLOWLIST_NEAR_CUTOFF_LIMIT` budget, preserving deterministic ordering and hard caps.
- Allocator: runtime can size dry-run/canary notional via `AI_SCREENER_ALLOCATION_*` controls instead of fixed per-trade sizing; if bankroll/caps produce no approved allocation, execution is skipped rather than falling back to the default notional.
- Runtime telemetry: artifacts include scan-volume recovery proof (`discovery_usable_bundle_target`, `discovery_candidate_budget`, `discovery_candidate_rows_seen`, `discovery_duplicate_market_count`, `discovery_book_probe_attempts`, `discovery_usable_bundle_shortfall`, `discovery_budget_exhausted`, `discovery_exhaustion_reason_counts`), compare-only shadow counterfactuals (`shadow_counterfactual_current_promotes`, `shadow_counterfactual_no_global_gate_promotes`, `shadow_counterfactual_recovered_promotions`, `shadow_counterfactual_recovered_family_counts`, `shadow_counterfactual_still_blocked_reason_counts`), compare-only forecast gate relaxation diagnostics (`forecast_gate_relaxation_*`), stable per-candidate artifact evidence (`candidate_evidence_version`, `candidate_evidence_available`, `candidate_evidence_count`, `candidate_evidence_truncated`, `candidate_evidence`), `effective_allowed_markets`, `configured_allowed_markets`, `auto_allowlist_markets`, `auto_allowlist_fail_closed`, `auto_allowlist_tie_extension_limit`, `auto_allowlist_near_cutoff_delta`, `auto_allowlist_near_cutoff_limit`, `auto_allowlist_family_priority`, `dynamic_allowed_markets`, `allocated_notional_total`, `runtime_regime_metrics`, `runtime_drift_metrics`, `calibration_report`, live-safety diagnostics (`live_block_reason_counts`, `live_block_reason_family_counts`), allowlist diagnostics (`promoted_live_allow_rate`, `allowlist_block_market_counts`, `allowlist_block_top_markets`), and execution cap diagnostics (`executor_max_live_submits_per_cycle`, `executor_max_live_notional_per_cycle`, `live_submit_attempts_in_cycle`, `live_submit_notional_attempted`, `executions_side_blocked`, `executions_cycle_cap_blocked`). Candidate evidence is an artifact-only mirror of already-computed decision traces and hypothesis metadata; it must not be treated as a policy/score/readiness change. Shadow counterfactual and forecast gate relaxation fields are offline `would-have` diagnostics only and must not be used as permission to relax live gates without a separate reviewed policy change.
- Default scanner notional is now clamped to `AI_SCREENER_MAX_ORDER_NOTIONAL` when scan rows do not provide `order_notional`, preventing false `order_notional_too_large` blocks during `$100` conservative profiles.
- Token requirement: real canary submit path requires non-empty `token_id`; scanner → parser → hypothesis pipeline now propagates token IDs into cycle execution metadata.
- Manual operator controls: `AI_SCREENER_EXECUTOR_FORCE_BLOCK=true` hard-blocks all execution attempts; `AI_SCREENER_EXECUTOR_MANUAL_RESET=true` clears persisted guard state on next cycle.

## Conservative profile for first `$100` live-capital test
Use this as the starting point before turning `dry_run=false`:
- `AI_SCREENER_CAPITAL_USD=100`
- `AI_SCREENER_MAX_ORDER_NOTIONAL=1`
- `AI_SCREENER_EXECUTOR_MAX_LIVE_SUBMITS_PER_CYCLE=3`
- `AI_SCREENER_EXECUTOR_MAX_LIVE_NOTIONAL_PER_CYCLE=5`
- `AI_SCREENER_ALLOCATION_BANKROLL=5`
- `AI_SCREENER_ALLOCATION_MAX_NOTIONAL_PER_MARKET=1`
- `AI_SCREENER_ALLOCATION_MAX_NOTIONAL_PER_FAMILY=2`
- `AI_SCREENER_EXECUTION_MIN_ADJUSTED_SCORE=0.85`

Recommended activation sequence:
1. Keep `AI_SCREENER_EXECUTOR_DRY_RUN=true`, run preflight + smoke, and verify new cap fields in artifact.
2. Set credentials (`POLYMARKET_API_KEY`, `POLYMARKET_PRIVATE_KEY`, `POLYMARKET_PASSPHRASE`, `POLYMARKET_L1_PRIVATE_KEY`, `POLY_ADDRESS`; plus `POLY_FUNDER_ADDRESS` / `POLYMARKET_SIGNATURE_TYPE` when signer != funder) and run preflight again.
3. Validate the current fail-closed contract: `AI_SCREENER_EXECUTOR_DRY_RUN=false bash deploy/scripts/live-canary-preflight.sh` should first fail closed with `AI_SCREENER_POLYMARKET_ENABLE_TARGET_ADAPTER_RUNTIME=true is required when dry_run=false` before requiring live credentials. Only after the explicit target-runtime gate and credentials are present should deeper capability blockers be investigated.
4. Do not flip batch/live-canary into real submit yet. Keep `AI_SCREENER_EXECUTOR_DRY_RUN=true` until legacy transport is retired and the seeded runtime control-plane seam is promoted through a target-runtime path with operator-reviewed cutover evidence.
5. If preflight reaches a different real-submit path before the explicit target-runtime opt-in, stop and investigate before attempting any live change.

## Safe scaling protocol (momentum-first, $100 profile)
Use this when you are already stable in dry-run and want to expand allowlist coverage without loosening risk caps.

1. Keep hard caps unchanged:
   - `AI_SCREENER_MAX_ORDER_NOTIONAL=1`
   - `AI_SCREENER_EXECUTOR_MAX_LIVE_SUBMITS_PER_CYCLE=3`
   - `AI_SCREENER_EXECUTOR_MAX_LIVE_NOTIONAL_PER_CYCLE=5`
   - `AI_SCREENER_ALLOCATION_MAX_NOTIONAL_PER_MARKET=1`
   - `AI_SCREENER_ALLOCATION_MAX_NOTIONAL_PER_FAMILY=2`
2. Enable momentum-first auto-allowlist wave:
   - `AI_SCREENER_AUTO_ALLOWLIST_SIZE=6`
   - `AI_SCREENER_AUTO_ALLOWLIST_WINDOW_CYCLES=120`
   - `AI_SCREENER_AUTO_ALLOWLIST_MIN_BLOCK_COUNT=2`
   - `AI_SCREENER_AUTO_ALLOWLIST_FAMILY_PRIORITY=momentum_exhaustion_reversal`
3. Run at least one full observation window (>=120 cycles) before any next wave.
4. Promote to next family only if all go/no-go checks pass.

Go/no-go checks for each wave (fail any => stop and rollback family expansion):
- `guard_tripped == false` for the full window.
- `executions_cycle_cap_blocked / executions_blocked <= 0.25`.
- `live_block_reason_counts.order_notional_too_large == 0`.
- `promoted_live_allow_rate` does not drop by more than 10 percentage points versus previous window.
- `runtime_regime_metrics["sharpe_proxy"] >= 0` and `runtime_drift_metrics["realized_edge_bps"] > 0`.

Rollback action:
- Remove the last added family from `AI_SCREENER_AUTO_ALLOWLIST_FAMILY_PRIORITY`, restart `ai-screener-cycle.timer`, keep dry-run/live caps unchanged, and re-observe for one full window.
