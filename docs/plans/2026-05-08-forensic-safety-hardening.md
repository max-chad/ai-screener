# Forensic safety hardening implementation plan

Base audited snapshot: `603660314ea46620f0f5a6ae6726c5da145ce9b9`.

Active PR: https://github.com/max-chad/ai-screener/pull/23
Current head after DOCX review closeout batch: `0e5ee6b9b99658e3e79fcb2e8fa5e4d671849659`.

## Goal

Create one long-lived draft PR for forensic/safety hardening and land safe P0/P1 fail-closed fixes without enabling live trading or weakening advisory/runtime boundaries.

## Scope completed in PR #23

### Slice 1: fail-closed safety input hardening — `162acdf`

- invalid safety boolean env values fail closed;
- corrupt execution guard state trips fail-closed;
- execution guard state writes are atomic;
- future freshness timestamps block live decisions;
- future cross-venue quote books are blocked;
- venue order books reject bool, NaN, infinity and out-of-unit prices;
- venue depth uses notional capacity, not raw token size;
- EV diagnostics reject boolean probabilities;
- cross-venue EV rejects boolean numeric fields;
- real-submit preflight requires explicit target adapter runtime opt-in before credentials.

### Slice 2: durable live intent and idempotency — `928f3bd`

- pending order intent is persisted before external order submission;
- persistence failure, missing store, corrupt JSONL, duplicate ID, or conflicting ID blocks before submit;
- JSONL scan+append is protected by `fcntl.flock(LOCK_EX)`, flush, file fsync, and best-effort directory fsync;
- executor-injected submitter paths also cross the durable intent boundary;
- live cycle env defaults `AI_SCREENER_PRE_SUBMIT_INTENT_PATH` to `artifacts/live/pre_submit_intents.jsonl`;
- persisted intent records avoid API credentials/private keys/passphrases.

### Slice 3: JSONL storage/artifact integrity — `935aacc`

- shared `JsonlStorage` appends are serialized with `fcntl.flock`;
- append writes are flushed, file-fsynced, and directory-fsynced;
- JSONL reads fail closed on malformed or non-object rows with line-specific `JsonlStorageError` blockers;
- shadow trade observation rewrites keep temp-file + atomic replace semantics while adding writer locking and fsync before publication.

### Slice 4: category provenance source binding — `f3be8e8`

- Phase 3 category readiness is keyed by `(market_category, market_category_source)`;
- family governance rows carry `market_category_source`;
- ready-looking category rollups from another provenance source fail closed with `category_source_mismatch` instead of leaking readiness into allowlist review.

### Slice 5: forensic readiness followups — `0a27a11`

- richer pre-submit intent lifecycle rows for submitted/reconcile terminal/error paths;
- strict Phase 3 governance schema mode with source/generated row-count enforcement;
- missing fee, adverse-selection delay, and capacity-source blockers in structural fill stress reasons;
- Polymarket ingest blocks duplicate CLOB token IDs, token/outcome count mismatches, and stale/future/invalid quote-book timestamps;
- observe-only wrapper uses `setsid` plus process-group TERM/KILL fallback.

### Slice 6: DOCX review closeout edge cases — `0e5ee6b`

- executor-injected submitter path validates `limit_price` before pre-submit intent persistence;
- missing/invalid `limit_price` blocks before submitter call and does not create ledger pollution;
- observe wrapper process-group cleanup has a functional child/grandchild kill regression;
- cleanup stores the child process-group id and kills that group even if direct child liveness changes;
- DOCX-derived closeout/post-merge roadmap saved as `docs/plans/2026-05-09-pr23-closeout-and-evidence-roadmap.md`.

## Non-goals and safety boundaries

This PR does not enable live trading, submit orders, cancel orders, use credentials, or weaken gates.

Advisory/reporting evidence remains advisory/non-runtime. Observe-only data collection is evidence triage only, not profit proof and not canary authorization.

## Remaining work after PR #23

These are intentionally not treated as merge blockers for this draft once the closeout gates pass, unless review finds a direct safety regression:

1. Runtime control-plane recovery from `pre_submit_intents.jsonl` after restart/reconnect.
2. Universal strict artifact readers and row-count enforcement beyond Phase 3 governance: replay artifacts, cycle rollups, report artifacts, and summary loaders.
3. Full missing fee/adverse-selection/capacity blockers across replay, EV diagnostics, profitability scorecards, monetization/readiness summaries, and Phase 3 governance.
4. Broader numeric-helper sweep for bool/NaN/Inf/out-of-range coercion outside the paths already hardened.
5. Client-level Polymarket parser strictness where primary ingest shielding is not enough.
6. Wide observe data analysis after 12-24 hours of cycles, especially `cross_venue_ev_available_count == 0` classification.

## Premortem

**Frame:** six months from now, this hardening PR failed despite passing tests.

**Most likely failure:** the PR bundled many safety changes, but one regression updated a shared semantic such as order-book depth from raw contracts to notional while leaving snapshot/report tests and docs with old expectations. Reviewers then trusted green targeted tests but missed downstream behavior drift.

**Most dangerous failure:** a fail-closed guard silently became fail-open at a live boundary because malformed env/state/timestamp/economic input was normalized into a default instead of becoming an explicit blocker.

**Hidden assumption:** closing a blocker in one path, such as structural fill stress reasons, means it is closed across the whole evidence pipeline. It is not; replay, EV, scorecards, reports, and runtime control need separate evidence.

**Plan changes from premortem:**

- Keep PR #23 as a draft until closeout validation and docs/evidence sync are complete.
- Verify every changed live/trading path with tests that assert blockers, not just no exceptions.
- Keep larger economic/readiness completeness work in follow-up PRs instead of endlessly expanding #23.
- Inspect diff manually for accidental runtime authorization, credential use, or advisory-to-runtime leakage.

## Validation commands

```bash
pytest tests/live/test_polymarket_executor.py tests/live/test_polymarket_submitter.py tests/deploy/test_observe_only_systemd.py -q
./scripts/lint.sh
./scripts/test.sh
./scripts/build.sh
git diff --check
python -m compileall -q src tests
```

## Latest targeted validation

On head `0e5ee6b`:

- RED confirmed for missing/invalid `limit_price` injected-submit path before implementation: new tests failed because the executor still called the injected submitter and produced a submitted result.
- After implementation: the two new injected-submit tests passed.
- Observe process-group functional cleanup test passed.
- Targeted live/deploy suite passed: `98 passed`.
- `git diff --check` passed.
- `python -m compileall -q src tests` passed.

Full repo gates are the next closeout step before converting PR #23 from draft/merge consideration.
