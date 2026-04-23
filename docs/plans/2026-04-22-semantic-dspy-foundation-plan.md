# Semantic + DSPy foundation plan — point-in-time semantics, executable structural edge, market-prior hybrid modeling

Goal: evolve ai-screener from a mostly rule-based scanner into a semantic-native prediction-market engine where deterministic execution/risk controls stay fail-closed, DSPy improves semantic understanding in shadow mode, and any ML layer only updates market priors after proving value out of sample.

Architecture:
- Keep the current scanner -> coordinator -> live safety -> executor pipeline deterministic for all live-critical decisions.
- Extend the semantic substrate first: point-in-time rules snapshots, stronger claim identity, richer resolution-risk metadata, and better journal persistence.
- Add DSPy as a cached shadow semantic overlay, then add a simple market-prior residual model, and only later let those layers influence monitor/scoring decisions.

Constraints:
- No live-submit risk expansion.
- No midpoint-only alpha claims; execution-aware edge must be depth/fee/slippage aware.
- No DSPy calls in the live-critical path during the first rollout waves.
- Every code change follows TDD with targeted tests first, then full suite.

---

## Wave 1 — point-in-time semantic substrate

Files:
- Modify: `src/signals/features.py`
- Modify: `src/signals/scenario_parser.py`
- Modify: `src/signals/hypothesis_engine.py`
- Modify: `src/storage.py`
- Modify: `src/agents/coordinator.py`
- Modify: `src/ingest/polymarket_ingestor.py`
- Create: `src/semantics/rules_snapshot.py`
- Update tests: `tests/signals/test_scenario_parser.py`, `tests/signals/test_hypothesis_engine.py`, `tests/test_storage_jsonl.py`, `tests/agents/test_coordinator.py`
- Create tests: `tests/semantics/test_rules_snapshot.py`

Objective:
- Persist point-in-time semantic metadata with every market/hypothesis/journal row.
- Add canonical snapshot fields such as `rules_hash`, `rules_snapshot_ts`, `source_type`, `clarification_seen`, and revision/late-source exposure flags.
- Ensure parser -> hypothesis -> journal propagation is deterministic and backward-compatible.

Exit criteria:
- A hypothesis can be traced back to the exact rules/source snapshot visible at signal time.
- Storage round-trips preserve the new semantic metadata.
- No new fields are required for execution to remain fail-closed.

---

## Wave 2 — DSPy semantic shadow layer

Files:
- Modify: `pyproject.toml`
- Create: `src/semantics/dspy_signatures.py`
- Create: `src/semantics/dspy_pipeline.py`
- Create: `src/semantics/dspy_cache.py`
- Modify: `src/semantics/resolution_risk.py`
- Modify: `src/semantics/claim_graph.py`
- Update tests: `tests/semantics/test_resolution_risk.py`, `tests/semantics/test_claim_graph.py`
- Create tests: `tests/semantics/test_dspy_pipeline.py`, `tests/semantics/test_dspy_shadow_fallback.py`

Objective:
- Add structured DSPy modules for:
  - canonical claim extraction,
  - resolution ambiguity assessment,
  - pairwise claim relation classification.
- Run DSPy in shadow mode with cache-by-rules-hash and deterministic fallback to current rule-based logic.
- Record DSPy outputs in artifacts/journal for comparison without affecting live execution.

Exit criteria:
- DSPy failures degrade safely to deterministic rules.
- Structured outputs are validated and cached.
- Runtime can operate with DSPy absent or disabled.

---

## Wave 3 — claim graph and structural monitor 2.0

Files:
- Modify: `src/semantics/claim_graph.py`
- Modify: `src/strategies/structural_monitor.py`
- Modify: `src/signals/features.py`
- Modify: `src/signals/scanner.py`
- Update tests: `tests/semantics/test_claim_graph.py`, `tests/strategies/test_structural_monitor.py`, `tests/signals/test_scanner.py`

Objective:
- Move from event-id clustering only to claim/payoff-aware relation typing.
- Distinguish `exact_equivalent`, `near_equivalent`, `subset`, `superset`, `complementary`, `threshold_ladder`, and `timeframe_ladder`.
- Keep structural rows monitor-only until downstream evidence proves executable edge.

Exit criteria:
- Claim graph can cluster related markets even when metadata is incomplete but semantics align.
- Structural summaries become less scan-order dependent and more semantically faithful.

---

## Wave 4 — executable structural arb monitor

Files:
- Create: `src/sim/fill_simulator.py`
- Create: `src/strategies/structural_arb_monitor.py`
- Modify: `src/sim/executor.py`
- Modify: `src/run_cycle.py`
- Update tests: `tests/test_run_cycle.py`, `tests/sim/test_executor.py`
- Create tests: `tests/sim/test_fill_simulator.py`, `tests/strategies/test_structural_arb_monitor.py`

Objective:
- Replace midpoint fantasy with executable basket accounting.
- Compute VWAP/depth-aware basket sums, effective spread, fee-aware executable edge, and slippage reserve.
- Alert only when net structural edge stays positive after realistic cost floor.

Exit criteria:
- Structural opportunities are priced from order-book depth rather than midpoint.
- Artifacts expose executable vs displayed edge separately.

---

## Wave 5 — market-prior hybrid forecaster

Files:
- Create: `src/forecast/features.py`
- Create: `src/forecast/hybrid_model.py`
- Create: `src/validation/forecast_eval.py`
- Modify: `src/validation/backtester.py`
- Modify: `src/validation/feedback.py`
- Update tests: `tests/validation/test_backtester.py`, `tests/validation/test_feedback.py`
- Create tests: `tests/forecast/test_hybrid_model.py`, `tests/validation/test_forecast_eval.py`

Objective:
- Model residual improvement over market price rather than outcome-from-scratch.
- Evaluate with walk-forward Brier/log-loss/calibration plus simulated net PnL after costs.
- Use semantic and microstructure features, but require out-of-sample proof before any runtime promotion.

Exit criteria:
- Beats market baseline on at least one fixed-horizon evaluation in walk-forward tests.
- Remains positive after realistic fee/slippage assumptions.

---

## Wave 6 — controlled promotion into runtime scoring

Files:
- Modify: `src/agents/validation_agent.py`
- Modify: `src/agents/coordinator.py`
- Modify: `src/run_cycle.py`
- Update tests: `tests/agents/test_validation_agent.py`, `tests/agents/test_coordinator_safety.py`, `tests/test_run_cycle.py`

Objective:
- Let semantic overlay and hybrid scoring influence monitor/reject/promote conservatively.
- Keep live submit gating deterministic and fail-closed.
- Require shadow evidence before promotion.

Exit criteria:
- Semantic overlay can lower confidence or add monitor-only blocks.
- No DSPy/ML layer can bypass kill switch, allowlist, caps, or inventory checks.

---

## Verification discipline

Repo-policy commands:
- `./scripts/lint.sh`
- `./scripts/test.sh`
- `./scripts/build.sh`

Local convenience command:
- `./scripts/check-local.sh`
- `make check`

Real validation commands per wave:
- `.venv/bin/pytest -q <targeted-tests>`
- `.venv/bin/pytest -q`
- `.venv/bin/python -m compileall -q src tests`

## First implementation slice

Start with Wave 1 only:
1. Save this plan.
2. Add failing tests for point-in-time semantic snapshot fields.
3. Implement minimal parser/hypothesis/storage propagation.
4. Run targeted tests, then full suite.
5. Commit as the first semantic-foundation increment.

---

## Progress checkpoint after PR #10 semantic iterations

Completed increments already merged into the active semantic-foundation PR branch:
- repo-local validation scripts (`scripts/lint.sh`, `scripts/test.sh`, `scripts/build.sh`, `scripts/check-local.sh`) plus OpenClaw repo-policy wiring for local lint/test/build preflight,
- point-in-time rules snapshot metadata propagation,
- DSPy shadow scaffold with safe fallback and disabled-by-default runtime wiring,
- semantic shadow telemetry propagation,
- claim graph telemetry foundation,
- structural monitor rows,
- semantic risk monitor rows,
- structural relation typing,
- structural dislocation interpretation,
- structural pair scaffolding,
- structural pair object normalization,
- structural pair viability scoring,
- directional `subset` / `superset` relation typing plus structural subset/superset monitor rows derived from deterministic strictness comparisons,
- deterministic structural fill simulation stub,
- depth-aware structural arb assessment telemetry via `src/strategies/structural_arb_monitor.py`,
- parsed bid/ask order-book ladders plus VWAP-style leg fill telemetry (`levels_consumed`, `filled_notional`, `unfilled_notional`),
- requested vs executable basket notional telemetry (`executable_notional`, `fill_ratio`, `partial_fill_status`, bottleneck markets),
- adaptive basket resize hints plus clipped-notional-aware structural ranking telemetry (`recommended_notional`, `recommended_edge_bps`),
- asymmetric bundle resize diagnostics (`depth_asymmetry_ratio`, `resize_driver`, resize-driver market ids) for complementary / multi-leg structural baskets,
- generalized structural bundle composition telemetry (`composition_mode`, `composition_leg_count`, `composition_market_ids`) for multi-market complementary sets,
- admissible sub-basket search telemetry (`search_leg_count`, `search_market_ids`, `excluded_market_ids`, `selection_reason`, `admissible_combination_count`) for cross-leg complementary composition search,
- bundle-vs-subset comparison telemetry (`comparison_mode`, reference composition fields, score/notional/edge deltas, degraded-market ids, comparison reasons) for mixed-depth complementary execution tradeoffs,
- generalized stress-driver diagnostics (`stress_leg_market_ids`, `stress_driver_reasons`, reference stress attribution) plus cycle-level comparison/stress aggregation telemetry for repeated degraded-leg patterns,
- Wave 5 bootstrap forecast modules (`src/forecast/features.py`, `src/forecast/hybrid_model.py`, `src/validation/forecast_eval.py`) for deterministic residual modeling over market priors,
- walk-forward offline forecast evaluation hooks in `src/validation/backtester.py`,
- feedback snapshot helpers in `src/validation/feedback.py` for reusing family/market priors inside forecast feature extraction,
- deterministic forecast dataset reconstruction from decision journal history plus current scan prices via `src/forecast/dataset.py`,
- multi-horizon forecast labels from journal history via `src/forecast/labels.py`,
- dataset-coverage diagnostics via `src/forecast/coverage.py` (family/horizon counts, concentration warnings, sparse-slice detection),
- per-family / per-horizon forecast scorecards via `src/forecast/scorecards.py` with deterministic strong/weak segment summaries, undersized-slice skips, dominant-market warnings, accepted-segment market rollups for top contributing markets, recency-aware stability diagnostics, label-source / evidence-quality diagnostics, cross-horizon family consistency rollups, family robustness leaderboards, recent-vs-full-history family robustness trend diagnostics, family concentration drift diagnostics, dominant-market churn diagnostics, support-core overlap diagnostics, support-basket stability diagnostics, support-basket balance leaderboard diagnostics, support-basket balance contributor diagnostics, support-basket driver concentration diagnostics, support-basket driver persistence diagnostics, support-basket driver switch severity diagnostics, support-basket driver handoff diagnostics, support-basket driver handoff pair leaderboard diagnostics, and support-basket driver handoff pair severity-mix diagnostics,
- artifact-level offline forecast summary fields in `src/run_cycle.py` (`forecast_dataset_rows`, `forecast_dataset_family_counts`, `forecast_dataset_horizon_counts`, `forecast_dataset_label_source_counts`, `forecast_eval`, `forecast_eval_by_horizon`, `forecast_eval_primary_horizon`, `forecast_coverage_*`, `forecast_scorecard_*`) without touching runtime promotion or live submit logic.

Important implementation note:
- The current structural relation taxonomy is intentionally more execution-oriented than the original high-level wave text.
- In practice the repo now uses `complementary_action` and `comparator_split` in addition to `exact_equivalent`, `near_equivalent`, `threshold_ladder`, and `timeframe_ladder`.
- `subset` / `superset` are now implemented as directional deterministic relation overlays derived from threshold/comparator/timeframe strictness, while the execution-oriented ladder/split relation types remain available alongside them.

This means Wave 3 has advanced beyond the initial monitor-only relation-typing checkpoint, and Wave 4 now covers order-book ladder parsing, VWAP-style execution telemetry, explicit basket clipping / partial-fill semantics, adaptive resized-basket guidance, asymmetric bundle hardening for complementary structures, generalized bundle-composition telemetry for multi-market complementary sets, cross-leg admissible sub-basket search for competing complementary compositions, mixed-depth bundle-vs-subset comparison telemetry for rejected full bundles, and generalized stress-driver / comparison aggregation telemetry for repeated degraded-leg patterns. Wave 5's offline evaluation layer is now complete: deterministic forecast feature extraction, residual hybrid-model scaffolding, walk-forward evaluation, journal-to-dataset reconstruction, multi-horizon label generation, per-horizon coverage diagnostics, per-family/horizon scorecards, dominant-market filters, accepted-segment market rollups, recency-aware stability diagnostics, label-source / evidence-quality diagnostics, cross-horizon family consistency rollups, family robustness leaderboards, recent-vs-full-history family trend diagnostics, family concentration drift diagnostics, dominant-market churn diagnostics, support-core overlap diagnostics, support-basket stability diagnostics, support-basket balance leaderboard diagnostics, support-basket balance contributor diagnostics, support-basket driver concentration diagnostics, support-basket driver persistence diagnostics, support-basket driver switch severity diagnostics, support-basket driver handoff diagnostics, support-basket driver handoff pair leaderboard diagnostics, and support-basket driver handoff pair severity-mix diagnostics all exist, while runtime promotion and live submit decisions remain untouched until Wave 6.

---

## Progress checkpoint after Wave 5 handoff pair severity mix diagnostics

Completed in this increment:
- recurring handoff-pair leaderboards now expose pair-level severity-mix rows derived from the existing handoff pair leaderboard layer
- deterministic severity-mix labels now distinguish severe-dominant, mild-dominant, and balanced recurring handoff pairs
- cycle artifacts now surface `top_severe_recurring_handoff_pairs` and `top_mild_recurring_handoff_pairs`

Guardrails preserved:
- No live-submit path changes.
- No runtime dependency on model inference.
- No hidden fallback from forecast outputs into validation/promotion.
- Diagnostics derive only from stored historical data.

Verification checkpoint:
- Artifacts can now explain not only which handoff pairs recur, but whether they recur mostly as severe or mild switching.
- Tests cover both deterministic severity-mix rollups and neutral empty-evidence behavior.

---

## Wave 5 closeout / Wave 6 handoff checkpoint

Wave 5 is considered closed in the repo state because:
- walk-forward forecast evaluation now has explicit proof points for the Wave 5 exit criteria: `tests/validation/test_forecast_eval.py::test_evaluate_forecast_model_beats_market_baseline_when_features_are_predictive` asserts hybrid Brier/log-loss improvement over the market baseline and positive net PnL after costs,
- `tests/validation/test_backtester.py::test_backtester_attaches_forecast_eval_when_samples_are_provided` verifies that the offline backtester carries forecast-eval evidence end-to-end,
- `tests/test_run_cycle.py::test_run_single_cycle_emits_offline_forecast_eval_summary` verifies that cycle summaries/artifacts surface `forecast_eval`, `forecast_eval_by_horizon`, `forecast_eval_primary_horizon`, coverage diagnostics, and scorecard outputs without changing runtime promotion,
- zero-outcome labels and exact `(market_id, token_id)` current-scan matching are fixed in the merged Wave 5 dataset/label pipeline, so offline diagnostics are grounded in deterministic labels rather than lossy fallbacks.

Guardrails preserved:
- No live-submit path changes.
- No runtime dependency on model inference.
- No hidden fallback from forecast outputs into validation/promotion.
- Offline scorecards remain advisory evidence only.

---

## Wave 6 closeout / runtime scoring promotion checkpoint

Wave 6 is considered closed in the repo state because:
- `src/agents/validation_agent.py` now applies one-way conservative runtime overlays: semantic ambiguity / risk may lower validation scores, and forecast shadow evidence may cap would-be promotions to monitor / reject, but shadow layers never boost scores above baseline confidence,
- `tests/agents/test_validation_agent.py` now covers semantic penalty lowering, semantic ambiguity promotion blocks, missing forecast shadow evidence caps, and robust forecast shadow evidence promotion,
- `tests/agents/test_coordinator_safety.py::test_coordinator_traces_shadow_penalties_and_blocked_promotions_fail_closed` proves coordinator traces preserve shadow penalties / block reasons while still refusing to open the live path for non-promoted rows,
- `tests/test_run_cycle.py::test_run_single_cycle_uses_runtime_shadow_evidence_to_cap_unproven_promotions` proves `run_cycle` derives runtime shadow evidence from offline forecast history before validation, exposes summary/artifact counts for shadow penalties / block reasons, promotes shadow-backed rows, and caps unproven rows,
- previously existing live-safety tests still stay green, confirming the shadow layer only constrains upstream validation and does not bypass deterministic kill switch / allowlist / score / execution gates.

Guardrails preserved:
- Semantic / forecast shadow layers only lower scores or cap promotions; they never grant a promotion that baseline scoring would not already allow.
- Governance, regime throttling, live safety, allocation, submit caps, and executor kill switches remain downstream deterministic gates.
- No DSPy call or ML inference was added to the live-critical path.
- Runtime artifacts now expose shadow-evidence counts and block reasons so promotion decisions remain auditable.

Next slice:
- This six-wave semantic + DSPy foundation plan is now complete; any further work should start from a new roadmap / PR rather than reopening unfinished Wave 6 items here.
