# Scan volume and runtime shadow recovery plan

> **For Hermes:** implement this on `bot/276792-scan-volume-recovery-plan`. Keep the first pass narrowly diagnostic-and-conservative: restore effective scan coverage, add stage-by-stage observability, and only compare alternative shadow policies in artifacts before changing live runtime behavior.

## Goal

Recover effective case coverage in live canary runs and make low-volume / zero-promotion behavior explicitly diagnosable, without weakening fail-closed live safety.

## Why this is the next slice

The latest deployed runtime is healthy from an execution-safety perspective, but it is now too quiet to be operationally informative:

- the latest completed service cycle (`cycle-1776957420.json`) scanned `206` rows and promoted `0`,
- recent pre-deploy cycles were typically scanning roughly `368-377` rows with `81-91` promotions,
- the manual diagnostic run with `AI_SCREENER_MARKET_LIMIT=10` only produced `24-29` rows, which made the system look much smaller than it really was,
- the latest full cycle also shows `51` promotion-capable rows blocked by `forecast_global_shadow_not_accepted`.

This means two different problems are currently entangled:

1. **input coverage is noisy and not target-usable-market aware**, and
2. **runtime shadow policy is conservative enough to silence promotions even when scanning still succeeds**.

The next slice should separate those effects instead of guessing.

## Research findings already verified

### Live runtime/config facts

From `/etc/ai-screener/runner.env` and the current service process:

- `AI_SCREENER_MARKET_LIMIT=50`
- `AI_SCREENER_EXECUTION_MODE=live_canary`
- `AI_SCREENER_EXECUTOR_DRY_RUN=true`
- `AI_SCREENER_PROMOTE_THRESHOLD=0.76`
- `AI_SCREENER_MONITOR_THRESHOLD=0.48`
- `AI_SCREENER_DYNAMIC_ALLOWLIST_SIZE=0`

So the production question is not “why does the service only scan 10 markets?” — it does not. The `24-29` result came from a one-off diagnostic run with an explicit temporary limit of `10`.

### Verified discovery behavior from this session

Using live probes against the current runtime code:

1. `PolymarketIngestor.discover_markets(limit=10)` returned `46` discovered rows.
2. The same configuration only produced `26` usable bundles with token/book data.
3. `limit=20` returned `89` discovered rows but only `51` usable bundles.
4. `PolymarketClient.get_markets(limit=10)` alone returned `10/10` bookable markets.
5. `PolymarketClient.get_events(limit=10)` expanded to `36` event-derived market rows, of which:
   - `16` were bookable,
   - `19` had no usable book,
   - `1` had no `clob_token_ids`.
6. The unusable event-derived rows were not abstract failures — live `get_book(token_id)` calls returned `HTTP 404` for them.

### Verified runtime-shadow behavior from this session

From `cycle-1776957420.json`:

- `scanned_hypotheses=206`
- `promoted=0`
- `monitored=84`
- `rejected=122`
- `runtime_shadow_evidence_required=true`
- `runtime_shadow_promotion_blocked_hypotheses=51`
- `runtime_shadow_promotion_block_reason_counts={"forecast_global_shadow_not_accepted": 51}`
- `forecast_eval.accepted=false`

So low visible activity currently comes from **both** a discovery/coverage issue and a global forecast-shadow block.

## Architecture

Treat this as a two-lane recovery problem.

### Lane A — coverage recovery

Make discovery and ingest target **usable/bookable market coverage**, not just raw upstream row count.

Principles:
- `/markets` is the canonical primary source.
- `/events` is a supplemental expansion source, not equal-weight primary discovery.
- a discovered market should count toward useful coverage only when it has the minimum data needed to build a bundle (`clob_token_ids` + at least one usable book).
- stage-by-stage counters must explain where rows are being lost.

### Lane B — shadow-policy diagnosis

Keep the current live decision path fail-closed for now, but add explicit counterfactual diagnostics showing:
- how many rows would have promoted without the global shadow-accept gate,
- how many were blocked only by the global gate versus family-level evidence,
- which families dominate the blocked set.

Do **not** weaken the live path in the first implementation slice. First make the evidence auditable.

## Non-goals

- No immediate funded-live rollout.
- No removal of allowlists, kill switch, or executor caps.
- No semantic-model rewrite.
- No broad strategy-threshold retuning in the first pass.
- No silent relaxation of `forecast_global_shadow_not_accepted` without compare-only evidence.

## Files to modify

Primary:
- `src/clients/polymarket_client.py`
- `src/ingest/polymarket_ingestor.py`
- `src/signals/scanner.py`
- `src/run_cycle.py`

Likely / optional depending on implementation shape:
- `src/agents/validation_agent.py`
- `src/forecast/scorecards.py`

Tests:
- `tests/clients/test_polymarket_client.py`
- `tests/ingest/test_polymarket_ingestor.py`
- `tests/signals/test_scanner.py`
- `tests/agents/test_validation_agent.py`
- `tests/test_run_cycle.py`

Docs:
- `docs/plans/2026-04-23-scan-volume-shadow-recovery-plan.md`

## Planned TDD slices

### Slice 1 — add stage-by-stage discovery and scan observability

**Status:** landed as the first next-wave artifact-only observability slice after the Phase A1 substrate checkpoint. This does not change live submit behavior, adapter defaults, websocket/network loops, forecast-shadow policy, or runtime readiness.

Add failing tests that prove `run_single_cycle()` artifacts can explain:
- how many rows came from `/markets` versus `/events`,
- how many discovered rows were dropped for `no_clob_token_ids`,
- how many were dropped because no token had a usable book,
- how many usable bundles reached feature parsing,
- per-family pre-validation hypothesis counts.

Implementation notes:
- avoid breaking current callers by adding a richer scanner result/report object instead of changing the public meaning of `scan()` abruptly,
- prefer counters that can be emitted in cycle artifacts without widening durable storage schemas.

Target artifact fields for this slice:
- `discovery_markets_primary_count`
- `discovery_markets_event_count`
- `discovery_discovered_total`
- `discovery_usable_bundle_total`
- `discovery_drop_reason_counts`
- `scan_family_counts`
- `scan_source_counts`

Landed behavior:
- `PolymarketIngestor.discover_markets()` and `PolymarketIngestor.ingest()` still return their legacy lists, while `discover_markets_with_report()` and `ingest_with_report()` expose report sidecars.
- Discovery reports preserve `/markets` versus `/events` source counts and `source_by_market_id`.
- Ingest reports count usable bundles and explicit drop reasons: `no_clob_token_ids`, `no_usable_book`, and `bundle_collection_error`.
- `InefficiencyScanner.scan()` still returns `list[dict]`, while `last_scan_report` exposes discovery counters plus pre-validation `scan_family_counts` and source counts.
- `run_single_cycle()` now emits the target fields into cycle summaries/artifacts, with safe defaults when scanner output is monkeypatched or no report is available.

### Slice 2 — make coverage target usable bundles, not raw discovered rows

Add failing tests for discovery behavior such as:
- direct `/markets` rows are preferred before event-derived supplements,
- event-derived rows without `clob_token_ids` never count toward target coverage,
- event-derived rows with only `404` books never count toward target coverage,
- the ingest path keeps fetching/supplementing until it reaches the configured usable target or exhausts a bounded fetch budget,
- duplicates between `/markets` and `/events` do not consume usable-budget twice.

Implementation notes:
- preserve `AI_SCREENER_MARKET_LIMIT` as the user-facing knob, but reinterpret it operationally as the target count for usable bundles / effective scan input,
- keep the first pass bounded: no unbounded crawling, no “fetch everything”,
- if upstream pagination/overfetch semantics are ambiguous, implement a conservative overfetch budget and stop with explicit artifact proof when exhausted.

Landed behavior:
- `PolymarketIngestor.ingest()` and `ingest_with_report()` now treat `limit` as a usable bundle target, returning at most that many bookable bundles.
- The ingest path probes primary `/markets` candidates first and only fetches supplemental `/events` candidates when the primary page does not satisfy the usable target.
- Candidate exploration is bounded to a conservative one-page overfetch budget per source; artifacts report target, budget, rows seen, duplicate count, book probe attempts, shortfall, budget exhaustion, and exhaustion reasons.
- Event rows without `clob_token_ids`, rows with no usable book, and duplicate market ids do not consume usable target coverage.
- Scanner and cycle artifacts propagate the new telemetry with safe defaults for monkeypatched scanner tests and legacy report paths.

### Slice 3 — export shadow counterfactuals without changing live behavior

Add failing tests that prove artifacts report:
- rows blocked by the current global shadow-accept rule,
- rows that would still be blocked under family-level evidence even if the global gate were ignored,
- rows that would become promotable in a compare-only alternative policy,
- per-family counts for the blocked and recovered sets.

Implementation notes:
- this slice is compare-only; live decisions must remain unchanged,
- prefer to compute the alternative counts in `run_cycle()` from existing decision traces / forecast metadata rather than widening journal persistence.

Target artifact fields for this slice:
- `shadow_counterfactual_current_promotes`
- `shadow_counterfactual_no_global_gate_promotes`
- `shadow_counterfactual_recovered_promotions`
- `shadow_counterfactual_recovered_family_counts`
- `shadow_counterfactual_still_blocked_reason_counts`

Landed behavior:
- `run_single_cycle()` now emits compare-only `shadow_counterfactual_*` fields in the returned summary and cycle artifact.
- The counterfactual ignores only `forecast_global_shadow_not_accepted`; family-level forecast evidence, semantic blockers, monitor-only caps, score thresholds, drift/regime, and governance remain binding in the comparison.
- Rows counted as recovered remain blocked/monitored/rejected by the actual runtime path. The fields do not affect validation, governance, allowlists, allocation, live-safety gates, executor dispatch, adapter selection, persistence schemas, or capability readiness.

### Slice 3.5 — offline multi-cycle artifact rollup/report

**Status:** implemented as an offline reporting checkpoint over existing `cycle-*.json` artifacts. This does not change runtime policy, discovery, adapters, readiness, environment defaults, or live submit behavior.

Add failing tests that prove operators can load a bounded latest-N artifact window and answer, from artifacts alone:
- whether the window has complete Slice 1-3 evidence,
- which cycles are missing Slice 1-3 evidence fields,
- which cycles have present-but-invalid field values,
- whether duplicate cycle IDs or skipped artifact files make the window incomplete,
- total scanned/promoted/monitored/rejected counts,
- total usable-bundle target/actual/shortfall counts,
- budget-exhausted and usable-shortfall cycle counts,
- merged discovery, scan-family/source, runtime-shadow-blocker, and shadow-counterfactual maps,
- quiet-cycle drivers: coverage shortfall, budget exhaustion, compare-only global-shadow recovery candidates, family/other shadow blockers, missing/invalid evidence, or no promotions observed.

Landed behavior:
- `src.reporting.cycle_artifacts` loads valid JSON object artifacts matching numeric `cycle-*.json`, rejects mismatched `cycle_id` values, reports malformed/non-numeric skipped artifact files, sorts by numeric cycle ID, and bounds to latest N valid cycles.
- `build_cycle_artifact_rollup()` and `rollup_cycle_artifacts()` return a deterministic `to_dict()` payload suitable for docs, tests, and operator copy/paste inspection.
- Missing Slice 1-3 fields populate `missing_fields_by_cycle`; invalid numeric/bool/count-map values populate `invalid_fields_by_cycle`; duplicate IDs and skipped files are also exposed. Any of these mark `evidence_complete=false`; aggregation defaults bad/missing values to safe empty totals without crashing.
- `shadow_counterfactual_*` remains compare-only diagnostic evidence and is not a readiness signal or permission to relax the global shadow gate.

### Slice 3.6 — offline rollup operator CLI

**Status:** implemented as a read-only operator convenience wrapper around the Slice 3.5 rollup library. This does not change runtime policy, discovery, adapters, readiness, environment defaults, artifact writing, or live submit behavior.

Landed behavior:
- `python src/reporting/cycle_artifacts.py /var/lib/ai-screener/artifacts --latest-n 20 --indent 2` emits the same deterministic `to_dict()` JSON payload as `rollup_cycle_artifacts(...).to_dict()`.
- `--indent` controls JSON formatting; `--strict-evidence` preserves stdout JSON but returns non-zero when the selected window has incomplete evidence.
- The CLI requires an explicit artifact directory, reads only existing `cycle-*.json` inputs, emits JSON on stdout, writes no files, and does not import live/runtime adapter paths or read runtime env defaults. With `--strict-evidence`, incomplete evidence may also emit a diagnostic on stderr.
- Tests prove deterministic script-path JSON output, configurable indentation, strict-evidence exit signaling, and that source artifact files are not modified by the CLI.

### Slice 3.7 — offline degradation-trigger rollup

**Status:** implemented after fresh dry-run evidence showed quiet cycles could be caused by drift throttling / monitor-only / score-threshold degradation triggers while Slice 3.6's rollup only reported `no_promotions_observed`.

Landed behavior:
- `degradation_trigger_counts` aggregates `degradation_triggers` from selected cycle artifacts without making it part of required evidence completeness.
- `quiet_cycle_driver_counts` now classifies degradation-trigger quiet causes as `drift_throttle`, `monitor_only_gate`, and `score_below_promote_threshold` in addition to the existing coverage/budget/shadow/missing-evidence drivers.
- This remains offline/reporting-only: it reads existing artifact JSON, changes no runtime decisions, writes no artifacts, and does not alter readiness semantics.

### Slice 3.8 — offline candidate-count degradation drilldown

**Status:** implemented as an offline/reporting-only extension to the existing artifact rollup/CLI. The selected `cycle-*.json` artifacts expose candidate/degradation evidence as stage counts (`proposed`, `decisions`, `decision_traces`, `journal_entries`, decision outcomes) and aggregate `degradation_triggers`; they do not expose general per-candidate/hypothesis IDs.

Landed behavior:
- `candidate_degradation_drilldown` reports `source=cycle_artifacts`, `granularity=candidate_counts_only`, and `candidate_identity_available=false` with an explicit reason instead of inventing candidate IDs.
- The drilldown aggregates candidate-count totals and per-cycle candidate counts for discovery rows, usable bundles, scanned/proposed/decided traces, journal entries, and promoted/monitored/rejected outcomes.
- It parses degradation trigger reasons into deterministic trigger-kind and `drift_throttle` buckets, including per-cycle trigger counts and malformed optional-trigger diagnostics, while leaving required Slice 1-3 evidence completeness unchanged.
- This remains offline/read-only: it reads existing artifact JSON, emits deterministic CLI JSON, writes no artifacts, reads no env/secrets/storage journals, changes no runtime decisions, and does not alter readiness semantics.

### Slice 3.9 — runtime artifact candidate evidence

**Status:** implemented as a runtime-artifact/reporting-only extension. Cycle artifacts now include stable per-candidate evidence objects so offline rollups can explain degradation by candidate/family/market key without reading journals or changing decisions.

Landed behavior:
- `cycle-*.json` includes `candidate_evidence_version=1`, `candidate_evidence_available`, `candidate_evidence_count`, `candidate_evidence_truncated=false`, and a deterministic `candidate_evidence` list derived from existing `DecisionTrace` + hypothesis metadata after decisions are already made.
- Each candidate row includes an escaped `v1` stable `candidate_key`, candidate identity fields (`hypothesis_id`, `market_id`, `token_id`, `family`, `trade_side`, `source_type`), final/validation/governance decisions, validation/degradation reason strings, overlay/promotion block reasons, score diagnostics, drift/regime diagnostics, and live-safety reasons.
- `candidate_degradation_drilldown` now reports `granularity=per_candidate` when every selected artifact exposes valid candidate evidence, `mixed_candidate_counts_and_per_candidate` for mixed historical windows, and the prior `candidate_counts_only` mode for older artifacts. If present candidate evidence has unsupported schema sentinels, count/truncation mismatches, or unstable/missing candidate keys, the rollup reports that invalidity and `--strict-evidence` returns non-zero while preserving JSON stdout.
- The rollup/CLI remains read-only/offline: it reads selected `cycle-*.json`, emits deterministic JSON, writes no artifacts, reads no env/secrets/storage journals, changes no scanner/runtime policy, and does not alter readiness semantics.

### Slice 3.10 — offline candidate degradation stability rollup

**Status:** implemented as an offline/reporting-only extension to the existing artifact rollup/CLI. The rollup now compares stable `candidate_evidence` rows across the selected latest-N artifact window without reading any source other than selected `cycle-*.json` payloads.

Landed behavior:
- `candidate_degradation_drilldown.per_candidate_evidence.multi_cycle_degradation_analysis` reports coverage, selected/present/absent/analyzed cycle IDs, invalid candidate-evidence cycles, duplicate candidate keys, recurrence counts, recurring exact candidate keys, and recurring family/market degradation reasons.
- Duplicate `candidate_key` values within a single cycle make that cycle invalid for candidate-evidence analysis, appear under `duplicate_candidate_keys_by_cycle`, propagate through `invalid_candidate_evidence_by_cycle`, and keep `--strict-evidence` non-zero via the existing invalid-field path.
- Mixed old/new artifact windows do not infer recurrence from legacy count-only artifacts, and invalid candidate-evidence cycles are excluded from the multi-cycle comparison even when individual rows are parseable.
- This remains offline/read-only/reporting-only: it reads selected `cycle-*.json`, emits deterministic JSON, writes no artifacts, reads no env/secrets/storage journals, changes no scanner decisions, runtime policy, live adapter behavior, submit/cancel/reconcile paths, environment defaults, or readiness semantics.
- Readiness remains `legacy_only` / `runtime_control_plane_seeded` / `operationally_ready=false`; blockers remain `compatibility_mode_legacy_only` and `legacy_transport_active`.

Operational verification after Slice 3.10:
- A three-cycle current-code dry-run observe window was collected with `AI_SCREENER_MARKET_LIMIT=50`, isolated temp storage/artifacts, and `AI_SCREENER_EXECUTOR_DRY_RUN=true`.
- The strict offline rollup over `/tmp/ai-screener-observe-1777051999-limit50/artifacts --latest-n 3` exited `0`, did not mutate source artifacts, and reported `evidence_complete=true`, no missing/invalid fields, no duplicate cycle ids, no skipped artifact files, and `granularity=per_candidate`.
- Coverage recovered to the configured usable target: `discovery_usable_bundle_target=150`, `discovery_usable_bundle_total=150`, `discovery_usable_bundle_shortfall=0`, `budget_exhausted_cycle_count=0`, and `usable_shortfall_cycle_count=0` across cycles `[1777051999, 1777052000, 1777052001]`.
- The same window scanned `124` hypotheses with `37` promoted, `12` monitored, and `75` rejected in dry-run mode; no orders were submitted and `guard_tripped=false` in each cycle.
- Shadow counterfactual recovery was not compelling: `shadow_counterfactual_current_promotes=37`, `shadow_counterfactual_no_global_gate_promotes=37`, and `shadow_counterfactual_recovered_promotions=0`; therefore Slice 4 is not triggered by this evidence.
- Multi-cycle candidate comparison was available with complete coverage: `candidate_key_recurrence_count=41`, `family_degradation_reason_recurrence_count=6`, `market_degradation_reason_recurrence_count=33`, and no invalid/duplicate candidate evidence cycles.

### Slice 4 — only if compare-only evidence is compelling, prepare a separate runtime-policy follow-up

This slice is explicitly conditional.

Only start it after several compare-only dry-run cycles show that:
- recovered promotions are not dominated by obviously weak families,
- recovered rows are not mostly semantic-risk or monitor-only cases,
- family-level evidence is materially more selective than the current all-or-nothing global gate.

If those conditions hold, prepare a separate narrow follow-up plan for one of these policies:
- allow family-robust rows to promote even when global acceptance is false,
- or downgrade the global gate from hard promotion-block to monitor-cap for a restricted subset,
- or keep the current global gate unchanged and conclude the real next lever is coverage only.

Do not combine this follow-up with coverage recovery in the same first PR.

## Validation

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

Targeted RED/GREEN loops:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/clients/test_polymarket_client.py tests/ingest/test_polymarket_ingestor.py`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/signals/test_scanner.py`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/agents/test_validation_agent.py tests/test_run_cycle.py tests/reporting/test_cycle_artifacts.py`

Operational verification after implementation:
- run one dry-run canary cycle with the normal server config,
- confirm artifacts now expose stage-by-stage discovery counters,
- confirm the configured `MARKET_LIMIT` is interpreted as effective usable coverage rather than raw noisy discovery count,
- compare `shadow_counterfactual_*` metrics for several cycles before changing any runtime policy.

## Success criteria

The first recovery PR is successful if all of these become true:

1. A cycle artifact can explain exactly where scan volume was lost.
2. The ingest/discovery path no longer lets non-bookable event spillover dominate effective coverage.
3. With `AI_SCREENER_MARKET_LIMIT=50`, the runtime aims for `50` usable bundles (or emits explicit exhaustion counters proving why it could not).
4. Shadow-policy comparison becomes auditable without changing live behavior.
5. We can answer “why was this cycle quiet?” from artifacts alone, without rerunning manual probes.

## Blocker criteria

Stop and report if any of these turns out true:

- Gamma pagination/limit behavior does not let us target usable coverage without an unsafe amount of overfetching.
- Event-derived rows cannot be made reliably bookable enough to justify supplementation.
- Exporting useful counterfactual shadow metrics requires broad persistence/schema churn rather than artifact-only reporting.
- Reaching usable coverage targets materially slows a cycle beyond acceptable live-canary latency.

## Immediate next execution order

1. Add discovery and scan counters to artifacts first.
2. Change ingest/discovery semantics to target usable/bookable coverage with explicit drop reasons.
3. Re-run dry-run service cycles and compare scanned rows, family mix, and drop reasons.
4. Add compare-only shadow counterfactual reporting.
5. Only then decide whether a separate runtime-shadow relaxation plan is justified.
