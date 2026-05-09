# Forensic safety hardening implementation plan

Base audited snapshot: `603660314ea46620f0f5a6ae6726c5da145ce9b9`.

Active PR: https://github.com/max-chad/ai-screener/pull/23
Current reviewed code head after final-review corrections: `211e73e4dd417df3d639b5e3ed4457406da87dc9`.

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

### Final DOCX-derived closeout batches — through `211e73e`

- runtime control-plane recovery from durable `pre_submit_intents.jsonl` added and surfaced as recovery counters/blockers;
- strict replay artifact source/generated row-count evidence and malformed-row handling propagated into report closeout blockers;
- venue/client/discovery parser boundaries hardened for bool, NaN/Inf, nonpositive prices, malformed quote maps, and untrusted Gamma volumes;
- expected-value diagnostics require explicit fee, spread/slippage, adverse-selection, and capacity evidence before EV is available;
- Phase 3 governance, monetization summaries, and reviewer evidence require explicit `economics_evidence_complete is True`;
- persisted shadow observation replay preserves omitted fee/spread fields as missing evidence and blocks fill/markout eligibility;
- shadow-observation candidate-distribution EV diagnostics no longer turn missing adverse-selection/capacity/cost evidence into clean zero-cost positive EV;
- one small observe-only sample was analyzed in `docs/reports/2026-05-09-wide-observe-analysis.md` without live/canary or profitability claims.

## Non-goals and safety boundaries

This PR does not enable live trading, submit orders, cancel orders, use credentials, or weaken gates.

Advisory/reporting evidence remains advisory/non-runtime. Observe-only data collection is evidence triage only, not profit proof and not canary authorization.

## Remaining work after PR #23

These are intentionally not treated as merge blockers for this draft once the final closeout gates pass, unless review finds a direct safety regression:

1. Accumulate a wider 12-24h observe-only analysis beyond the checked-in small sample.
2. Continue broader numeric-helper hardening outside the parser/economics paths already covered.
3. Continue universal strict artifact-reader expansion for future/new report families beyond the replay/Phase 3/monetization evidence paths closed here.
4. Move from observe-only evidence triage toward canary only in a separate PR with explicit authorization, strict readiness evidence, and tiny-capital safety caps.

## Premortem

**Frame:** six months from now, this hardening PR failed despite passing tests.

**Most likely failure:** the PR bundled many safety changes, but one regression updated a shared semantic such as order-book depth from raw contracts to notional while leaving snapshot/report tests and docs with old expectations. Reviewers then trusted green targeted tests but missed downstream behavior drift.

**Most dangerous failure:** a fail-closed guard silently became fail-open at a live boundary because malformed env/state/timestamp/economic input was normalized into a default instead of becoming an explicit blocker.

**Hidden assumption:** closing a blocker in one path, such as structural fill stress reasons, means it is closed across the whole evidence pipeline. It is not; replay, EV, scorecards, reports, and runtime control need separate evidence.

**Plan changes from premortem:**

- Keep PR #23 as a draft until final closeout validation and docs/evidence sync are complete.
- Verify every changed live/trading path with tests that assert blockers, not just no exceptions.
- Keep advisory evidence clearly separated from runtime authorization.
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

On head `211e73e`:

- Persisted replay missing-cost regression and shadow-distribution EV economics regression passed.
- Relevant replay/run-cycle/reporting suite passed: `256 passed`.
- Full repo gates are the next closeout step before converting PR #23 from draft/merge consideration.
