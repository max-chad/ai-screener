# Forensic safety hardening implementation plan

Base audited snapshot: `603660314ea46620f0f5a6ae6726c5da145ce9b9`.

## Goal

Create one long-lived draft PR for forensic/safety hardening and land the first safe P0/P1 fail-closed fixes without enabling live trading or weakening advisory/runtime boundaries.

## Scope of this first slice

This slice fixes the first P0/P1 fail-closed issues found in the forensic audit:

1. invalid safety boolean env values fail closed;
2. corrupt execution guard state trips fail-closed;
3. execution guard state writes are atomic;
4. future freshness timestamps block live decisions;
5. future cross-venue quote books are blocked;
6. venue order books reject bool, NaN, infinity and out-of-unit prices;
7. venue depth uses notional capacity, not raw token size;
8. EV diagnostics reject boolean probabilities;
9. cross-venue EV rejects boolean numeric fields;
10. real-submit preflight requires explicit target adapter runtime opt-in before credentials.

## Non-goals

This patch does not enable live trading, submit orders, cancel orders, use credentials, or weaken gates.

It also does not yet fix:

- durable pre-submit intent persistence (implemented in slice 2; follow-up remains for richer status transitions/reconciliation of intent rows);
- richer submitted/terminal status transitions and reconciliation of live intent rows;
- category readiness provenance keying;
- missing-fee/adverse-selection readiness blockers;
- Polymarket duplicate token/outcome strict parsing;
- observe wrapper process-group cleanup.

## Premortem

**Frame:** six months from now, this hardening PR failed despite passing tests.

**Most likely failure:** the PR bundled many safety changes, but one regression updated a shared semantic such as order-book depth from raw contracts to notional while leaving snapshot/report tests and docs with old expectations. Reviewers then trusted green targeted tests but missed downstream behavior drift.

**Most dangerous failure:** a fail-closed guard silently became fail-open at a live boundary because malformed env/state/timestamp input was normalized into a default instead of becoming an explicit blocker.

**Hidden assumption:** the uploaded bundle is correct for the current `origin/main` snapshot. It was built for the current SHA, but direct `git apply --check` did not apply cleanly; the helper script did apply targeted replacements. That makes independent diff/test review mandatory.

**Plan changes from premortem:**

- Keep this as a draft PR with a narrow first commit and explicit remaining-work list.
- Verify every changed live/trading path with tests that assert blockers, not just no exceptions.
- Run repo policy gates and `git diff --check` before publishing.
- Inspect diff manually for accidental runtime authorization or credential use.

**Pre-execution checklist:**

- [x] Bundle path safety and checksum verified before extraction.
- [x] Patch/script compiled and applied only inside `/opt/repos/ai-screener`.
- [x] Targeted tests include live guard, safe adapter, venue model, EV, preflight, and run-cycle coverage.
- [ ] Full repo gates pass: `./scripts/lint.sh`, `./scripts/test.sh`, `./scripts/build.sh`.
- [ ] Draft PR is created as the single integration point for follow-up forensic/safety fixes.

## Validation commands

```bash
pytest \
  tests/live/test_execution_guard_state.py \
  tests/live/test_safe_adapter.py \
  tests/venues/test_normalized_outcome_markets.py \
  tests/signals/test_cross_venue_outcome_arbitrage.py \
  tests/validation/test_expected_value.py \
  tests/validation/test_cross_venue_ev.py \
  tests/deploy/test_live_canary_preflight.py \
  tests/test_run_cycle.py \
  -q

./scripts/lint.sh
./scripts/test.sh
./scripts/build.sh
git diff --check
python -m compileall -q src tests
```

## Follow-up sequence for the same PR

### Slice 2: durable live intent and idempotency — implemented in commit `928f3bd`

Persist a pending order intent before external order submission. If persistence fails, block before submit. Duplicate `client_order_id` with the same fingerprint blocks as `pre_submit_intent_duplicate`; the same ID with a different fingerprint blocks as `pre_submit_intent_conflict`. The cycle runner defaults the JSONL path to `artifacts/live/pre_submit_intents.jsonl`, overrideable by `AI_SCREENER_PRE_SUBMIT_INTENT_PATH`.

Remaining follow-up for a later slice: add richer submitted/terminal status transitions and reconciliation of intent rows.

### Slice 3: storage/artifact integrity — implemented in commit `this commit`

JSONL storage now serializes appends with `fcntl.flock`, flushes/fsyncs file data and containing directories, and fails closed on malformed or non-object JSONL rows with line-specific `JsonlStorageError` blockers. Shadow trade observation rewrites keep atomic temp-file replace semantics while adding writer locking and fsync before publication.

Remaining follow-up for a later slice: strict schema mode and explicit artifact row-count enforcement for generated replay/report artifacts.

### Slice 4: category provenance — implemented in commit `this commit`

Phase 3 category readiness is now keyed by `(market_category, market_category_source)`. Family governance rows carry `market_category_source`, require exact source provenance for readiness lookup, and fail closed with `category_source_mismatch` when a ready-looking category rollup exists only under a different source.

### Slice 5: economic missing-data blockers

Make missing fee/adverse-selection/capacity sources block readiness instead of becoming zero cost.

### Slice 6: Polymarket parser hardening

Strict duplicate token IDs, token/outcome length mismatch and stale/future venue timestamp validation.

### Slice 7: deploy process cleanup

Terminate observe wrapper child process groups, not just one child PID.
