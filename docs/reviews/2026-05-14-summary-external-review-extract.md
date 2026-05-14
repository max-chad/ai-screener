# External Review Extract: Summary.docx

Extracted: 2026-05-14T08:00:29Z

Source: uploaded file `Summary.docx`. This is a lightly normalized extraction intended to preserve the review theses for audit and synthesis.

Summary

Verdict: Fail

Короткая честная оценка зрелости: проект выглядит как серьёзно hardened research/observe pipeline, но не как система, которой можно доверять реальные live/canary submits. Местами safety реально продуман, местами оно существует в виде “мы написали слово fail-closed и теперь Вселенная обязана подчиниться”. Не обязана.

Аудируемый commit: 2745d23a40274760f7d082529f6a849dc6ecd39f.

Тесты/ruff/build локально не запускались: приватный репозиторий был доступен через GitHub connector, но контейнер не смог сделать git clone из-за DNS failure к github.com. Я проверял код через GitHub connector и статический forensic-аудит. GitHub workflow runs/statuses для commit оказались пустыми, поэтому “CI green” для этого состояния я не могу подтвердить.

Observe-only: allowed with caveats. Observe wrapper жёстко выставляет paper/dry-run/kill-switch/force-block, сбрасывает credential env vars и изолирует observe artifacts, что хорошо. Но отчёты всё равно нельзя трактовать как readiness/profitability proof без строгих artifact/JSONL checks.

Paper trading: blocked for decision confidence, допустим только как симуляция. Причина: JsonlStorage и часть report-readers могут превращать испорченные/строковые/NaN данные в “нормальные” значения при чтении, а paper-mode executor слишком рано возвращает paper_mode, не прогоняя весь payload validation path.

Canary/live: blocked. Главный блокер: runtime-control-plane readiness не является безусловным requirement для real submit path, хотя docs утверждают обратное. Recovery ledger может отсутствовать без recovery blocker, а preflight проверяет env/credentials/adapter runtime, но не доказывает heartbeat/recovery/open-order reconciliation readiness.


System Map

Entrypoints

Entry point Role Safety posture

python -m src.run_cycle Main cycle runner: ingest, scan, validate, report, optional execution Defaults are paper/dry-run/live disabled/kill-switch on. Runtime live safety still depends on config path.
deploy/scripts/observe-only-cycle.sh Wide observe-only collector Strong hard overrides: LIVE_ENABLED=false, KILL_SWITCH=true, EXECUTOR_DRY_RUN=true, EXECUTION_MODE=paper, FORCE_BLOCK=true, credentials unset. Good.
deploy/scripts/live-canary-preflight.sh Canary environment preflight Checks mode, live flag, kill switch, allowlist/dynamic allowlist, risk caps, credentials/signature, target runtime, import/network. Does not prove runtime control plane recovery/heartbeat readiness.
deploy/scripts/live-canary-smoke.sh One-shot canary smoke Refuses dry_run=false unless AI_SCREENER_ALLOW_LIVE_SMOKE=true; checks output keys/artifact creation. Still not a live-readiness proof.
scripts/secret_scan.py Conservative secret regex scan Useful but narrow: source/docs/scripts only by default, bounded suffixes, regex patterns limited.


Main modules

Layer Modules

Ingest src/clients/polymarket_client.py, src/ingest/polymarket_ingestor.py, src/clients/hyperliquid_client.py, src/ingest/hyperliquid_outcome_ingestor.py
Normalization src/venues/polymarket_adapter.py, src/venues/hyperliquid_outcome_parser.py, src/venues/models.py, src/clients/polymarket_constraints.py
Opportunity detection src/signals/scanner.py, src/signals/cross_venue_matching.py, src/signals/cross_venue_outcome_arbitrage.py, src/signals/hyperliquid_parity.py
Economics / EV src/validation/expected_value.py, src/validation/cross_venue_ev.py, src/validation/shadow_pnl.py, src/validation/shadow_execution_replay.py
Governance / reports src/reporting/cycle_artifacts.py, src/reporting/venue_artifacts.py, src/reporting/daily_report.py, scorecards/rollups
Paper/live execution src/live/safe_adapter.py, src/live/polymarket_executor.py, src/live/polymarket_submitter.py, adapters/factory
Runtime control src/live/runtime_control_plane.py, src/live/order_manager.py, src/live/heartbeat_watchdog.py, src/live/execution_guard.py
Storage/evidence src/storage.py, JSONL ledgers, cycle artifacts, shadow observations, completion/rollup artifacts


Data flow

Polymarket Gamma/CLOB + Hyperliquid /info
↓
client parsing + book/metadata normalization
↓
venue evidence rows
↓
cross-venue equivalence / scanner hypotheses
↓
validation + semantic/forecast/shadow diagnostics
↓
EV/economics diagnostics
↓
governance / scorecards / decision journal
↓
paper/live execution gate
↓
cycle artifacts + reports + rollups

Artifact flow

cycle runner
├─ JSON artifacts via atomic replace in run_cycle
├─ JSONL storage via append + advisory locks
├─ shadow observations via temp file + replace
├─ pre_submit_intents.jsonl via append + lock + fsync
└─ rollups via cycle_artifacts.py

Good part: cycle artifacts use temp file, os.replace, file fsync and directory fsync. JSONL appenders use advisory locks and fsync.

Bad part: schema/type validation after reading artifacts is inconsistent. Some layers fail closed, some silently coerce.

Runtime/control flow

candidate selected for execution
↓
LiveSafetyConfig / evaluate_live_order
↓
PolymarketExecutionConfig / execute_live_order
↓
force-block / guard / enabled / mode / dry_run
↓
optional runtime control plane readiness
↓
credentials / signer / funder checks
↓
balance/book/token/limit validation
↓
pre-submit intent append
↓
submitter / adapter submit
↓
intent status append + order manager + reconcile

The fatal word there is optional. Optional runtime control plane readiness is not acceptable for real canary/live.

Risk/evidence flow

raw market data
→ parsed market/book evidence
→ candidate evidence
→ expected_value_diagnostics / cross_venue_ev artifact
→ phase4 compare-only diagnostics
→ profitability gate dashboard
→ docs/runbooks/operator decisions

The EV layer is mostly conservative. cross_venue_ev blocks fallback/missing fee, non-exact equivalence, stale quotes, missing capacity and unsafe guardrails. That is good, and apparently someone briefly respected arithmetic before civilization resumed being suspicious.

Critical Issues

C-01: Runtime control plane readiness is not mandatory for real canary/live

Severity: Critical

Affected files/functions:

src/live/polymarket_executor.py

PolymarketExecutionConfig.require_runtime_control_plane_readiness

execute_live_order

deploy/scripts/live-canary-preflight.sh

docs/runbooks/mvp-ops.md


Exact failure mode: execute_live_order only blocks missing runtime control plane when require_runtime_control_plane_readiness=True. The dataclass default is False. live-canary-preflight.sh validates env, credentials, target runtime and caps, but does not prove runtime heartbeat/recovery/open-order reconciliation readiness. Docs say real-submit is gated by runtime-control-plane readiness, but the code path makes this conditional.

Realistic scenario: Operator runs live_canary, dry_run=false, target adapter runtime enabled, credentials present. Preflight passes. Executor submits without a supplied/ready runtime control plane because the readiness requirement was not forced. A reconnect/restart happens after a pending or accepted order; no heartbeat/recovery gate stops next submit.

Why existing tests missed it: Tests verify blocking when require_runtime_control_plane_readiness=True, but they do not assert that mode="live_canary" + dry_run=False must require runtime readiness by default.

Recommended fix: In execute_live_order, enforce:


real_submit = config.mode == "live_canary" and not config.dry_run
if real_submit:
require_runtime_control_plane_readiness = True

Then block with runtime_control_plane_missing if no control plane is passed, regardless of config. Also make live-canary-preflight.sh call a Python preflight that loads/replays pre_submit_intents.jsonl, requires heartbeat watchdog evidence, and fails on any readiness_blockers.

Required regression test:
tests/live/test_polymarket_executor.py::test_real_canary_requires_runtime_control_plane_by_default

Fixture: valid fake credentials, mode="live_canary", dry_run=False, no runtime_control_plane, injected submitter that would otherwise submit.

Expected: submitted=False, status="blocked", reasons=("runtime_control_plane_missing",), submitter call count 0.




---

C-02: Missing pre-submit recovery ledger is treated as clean recovery

Severity: Critical

Affected files/functions:

src/live/runtime_control_plane.py::recover_pre_submit_intents

src/live/polymarket_executor.py

src/live/polymarket_submitter.py


Exact failure mode: recover_pre_submit_intents(path) returns an empty summary when the ledger file does not exist. In a real submit system, missing durable intent ledger after restart is not “clean”; it is “we lost the black box after takeoff”. Existing recovery tests cover malformed/pending/submitted ledger rows, but not missing required ledger.

Realistic scenario: Order intent is written, submit accepted or half-accepted, process crashes, runtime/pre_submit_intents.jsonl is deleted/mounted incorrectly/not available after restart. Recovery sees no file and produces no blocker. Next cycle can submit again if runtime readiness is not enforced.

Why existing tests missed it: test_runtime_control_plane_recovery_surfaces_pending_and_malformed_ledger_blockers covers malformed/pending rows, not missing-ledger-in-real-submit mode.

Recommended fix: Add require_ledger_exists: bool to recovery or runtime config. For dry_run=false, missing ledger must append blocker pre_submit_intent_recovery_store_missing. live-canary-preflight.sh must fail on that blocker.

Required regression test:
tests/live/test_runtime_control_plane.py::test_recovery_blocks_missing_required_pre_submit_ledger

Fixture: path under tmp dir that does not exist.

Expected summary blocker: ("pre_submit_intent_recovery_store_missing",).

Expected readiness blockers include runtime_heartbeat_missing plus pre_submit_intent_recovery_store_missing.




---

C-03: JSONL storage can turn invalid booleans/NaN/Inf into usable evidence

Severity: Critical

Affected files/functions:

src/storage.py::JsonlStorage.list_decision_journal

src/storage.py::JsonlStorage.save_decision_journal

DecisionJournalEntry


Exact failure mode: JsonlStorage.list_decision_journal reconstructs many booleans via bool(row.get(...)). In Python, bool("false") == True and bool("0") == True. Numeric fields use float(...) without math.isfinite, so "NaN" and "Infinity" can enter decision journal fields like ev, edge_bps, capacity_notional, reference_price, etc. Writes use normal json.dumps, which can emit NaN unless allow_nan=False.

Realistic scenario: A corrupted artifact or schema-drifted JSONL row has "live_allowed": "false" or "forecast_accepted": "false". Reader converts it to True. Or EV/capacity fields contain NaN, poisoning ranking/report summaries.

Why existing tests missed it: tests/test_storage.py only tests InMemoryStorage filtering by cycle, not JsonlStorage type hardening, malformed booleans, NaN/Inf, or schema drift.

Recommended fix:

Add strict parsers:

_strict_bool_field(row, field)

_finite_float_field(row, field)

_finite_nonnegative_float_field(row, field)

_strict_int_field(row, field)


Reject string booleans in persisted JSONL unless explicitly parsed through a strict whitelist.

Use json.dumps(..., allow_nan=False) everywhere in storage and artifact writers.

On invalid persisted evidence, raise JsonlStorageError or produce explicit blocker, never zero-fill silently.


Required regression test:
tests/test_storage_jsonl_integrity.py::test_jsonl_decision_journal_rejects_string_bool_and_nan

Fixture JSONL rows:

{"live_allowed": "false", ...}

{"ev": "NaN", ...}

{"capacity_notional": "Infinity", ...}


Expected: JsonlStorageError with reason like jsonl_invalid_bool:decision_journal.jsonl:live_allowed or jsonl_nonfinite_float.




---

C-04: Paper mode returns before full payload validation

Severity: Critical for paper-readiness, High for live

Affected files/functions:

src/live/polymarket_executor.py::execute_live_order


Exact failure mode: The executor validates some fields before paper return, but mode="paper" returns paper_mode before live-specific validation such as token/side/limit price/inventory/book paths. That means paper results can look successful for payloads that would be rejected in real submit mode.

Realistic scenario: Candidate pipeline emits bad side/token/limit metadata. Paper cycle reports clean “paper mode” instead of surfacing token_id_missing, trade_side_invalid, or limit_price_required. Operator thinks dry-run path is healthy. It is not; it merely avoided looking.

Why existing tests missed it: Tests assert paper_mode for a valid request, but do not assert that invalid paper requests produce blockers instead of early success.

Recommended fix: Split validation from execution. Always run request validation before mode return. Return paper_blocked with exact reasons for invalid payloads.

Required regression test:
tests/live/test_polymarket_executor.py::test_paper_mode_still_validates_execution_payload

Fixture: ExecutionRequest(token_id="", side="hold", limit_price=None), mode="paper".

Expected: submitted=False, status="blocked" or paper_blocked, reasons include token_id_missing, trade_side_invalid, limit_price_required.



High Risk Issues

H-01: LiveSafetyConfig.allowed_markets=() means “no allowlist restriction”

Affected: src/live/safe_adapter.py::evaluate_live_order

Failure mode: If enabled=True, kill_switch=False, and allowed_markets=(), the allowlist check does not block. Tests only verify non-empty allowlist behavior and all-guards-pass with ("m-safe",), not empty allowlist with live enabled.

Fix: In real live/canary safety config, empty allowlist must block unless an explicit dynamic/auto allowlist artifact has been generated and validated in the same cycle.

Regression: enabled=True, kill_switch=False, allowed_markets=() → market_allowlist_missing.


H-02: Freshness is optional in LiveSafetyConfig

Affected: src/live/safe_adapter.py

Failure mode: require_freshness=False by default. Freshness works when enabled, and tests cover stale/future timestamps, but real live safety cannot depend on optional config.

Fix: For execution_mode=live_canary and dry_run=false, force require_freshness=True, max_data_age_seconds<=300, and block missing/future/stale timestamps.

Regression: live request with missing timestamp must block freshness_timestamp_missing.


H-03: Retry/idempotency after accepted-but-timeout submit is not proven

Affected: src/live/polymarket_submitter.py, src/live/polymarket_executor.py

Failure mode: Pre-submit intent is persisted before submit, which is good. But if the exchange accepts a submit and network/post response fails, retry can duplicate unless py-clob/order nonce/client order ID semantics absolutely prevent it. The code has deterministic client-order fingerprinting, but the test suite does not prove accepted-then-timeout behavior.

Fix: On post timeout after pre-submit intent, reconcile by client/order fingerprint before retry. If reconcile cannot prove no order exists, block submit_acceptance_uncertain.

Regression: fake client post_order accepts internally then raises timeout; second attempt must not call post again until reconciliation proves safe.


H-04: Recovery ledger conflict detection is write-time strong, recovery-time weaker

Affected: src/live/runtime_control_plane.py::recover_pre_submit_intents

Failure mode: Write path detects duplicate/conflicting pre-submit intents, but recovery groups latest rows by client_order_id and does not visibly re-validate duplicate fingerprint conflicts in a corrupted/manual ledger.

Fix: Recovery must scan all intents per client ID and block pre_submit_intent_recovery_conflicting_fingerprints.

Regression: ledger with same client_order_id but different fingerprint → readiness blocker.


H-05: Status rows have no monotonic timestamp/sequence

Affected: src/live/polymarket_submitter.py, src/live/runtime_control_plane.py

Failure mode: Recovery selects latest status by file order. If rows are appended out-of-order, manually merged, or duplicated after restore, state can be misclassified.

Fix: Add monotonic intent_sequence, created_at_ns, and writer_run_id. Recovery sorts by sequence and blocks missing/duplicate sequence.

Regression: out-of-order terminal then submitted rows must block, not silently pick last text row.


H-06: Static adapter capabilities are optimistic

Affected: src/live/polymarket_target_adapter.py, src/live/polymarket_adapter_protocol.py, src/live/polymarket_capability_probe.py

Failure mode: Target adapter exposes submit/reconcile/cancel/cancel_all/heartbeat capability statically, but _assert_runtime_ready still blocks unless target runtime is enabled. Static capabilities are not operational readiness.

Fix: Capability probe must report capability_declared vs capability_operationally_ready.

Regression: target adapter runtime disabled → declared submit true, operational submit false, readiness blocker target_adapter_runtime_not_ready.


H-07: Polymarket client silently defaults some schema drift to safe-looking zeros

Affected: src/clients/polymarket_client.py

Failure mode: parse_market defaults fields like liquidity/volume/open interest to 0.0 when missing/unparseable; booleans like active, accepting_orders, enable_order_book have defaults. This is acceptable for discovery filtering only if downstream gets explicit schema-miss counters. Otherwise “no data” becomes “zero but clean”.

Fix: Emit schema_miss_counts / parse_blockers for missing critical fields: token IDs, outcome names/prices, accepting orders, liquidity, updated_at.

Regression: market payload missing clobTokenIds should produce schema_miss:clob_token_ids, not just empty token map.


H-08: Duplicate Polymarket token IDs are deduped in some paths rather than surfaced

Affected: src/live/polymarket_submitter.py, src/clients/polymarket_client.py, src/venues/polymarket_adapter.py

Failure mode: Token extraction often dedupes using dict.fromkeys or skips duplicates. Dedupe is useful, but duplicate token IDs from API/schema drift should become evidence blocker, not invisible cleanup.

Fix: Preserve duplicate_clob_token_ids count/reason in market evidence and block live submit for affected market.

Regression: Gamma market with duplicated token IDs → blocker duplicate_clob_token_ids.


H-09: Path boundaries are too permissive for runtime state

Affected: load_config_from_env, pre_submit_intent_path, storage/artifacts dirs

Failure mode: AI_SCREENER_PRE_SUBMIT_INTENT_PATH can point outside runtime_state_dir. That may be intentional for ops, but for a safety ledger it enables accidental wrong mount, wrong user, or escaped path.

Fix: Resolve path and require it under runtime_state_dir unless AI_SCREENER_ALLOW_EXTERNAL_RUNTIME_LEDGER=true is set.

Regression: env path /tmp/other/pre_submit_intents.jsonl → pre_submit_intent_path_outside_runtime_state_dir.


H-10: Secret scan exists but is too narrow as the only defense

Affected: scripts/secret_scan.py

Failure mode: It scans common source/docs suffixes and limited patterns. It does not cover all artifact/log directories by default, JWT/Bearer variants broadly, OpenAI/Anthropic keys, Polymarket API credential JSON blocks, or accidental log dumps.

Fix: Add entropy scan, provider key patterns, artifact/log scan mode, and CI job that fails on findings.

Regression: fixture containing sk-ant-..., Bearer ..., OPENAI_API_KEY=sk-..., Polymarket credential JSON → scan fails.


Medium / Low Issues

M-01: Env numeric parsing silently falls back for many risk/economic knobs

_float_env and _int_env return defaults on parse errors. For safety booleans, parsing is strict, which is good. For risk caps, bankroll, thresholds and fees, typo-to-default is still operationally dangerous.

Fix: Use strict parsing for all execution, allocation, fee, threshold and calibration knobs. Defaults only when env var is absent, not malformed.

M-02: Observe-cycle lock is Linux-centric

_process_start_ticks uses /proc/{pid}/stat. On non-Linux systems this returns None, reducing stale-lock discrimination. The lock still mostly works, but portability is degraded.

Fix: Document Linux-only behavior or use cross-platform lock library with pid/start-time fallback.

M-03: Artifact lineage says current-cycle hashes, not atomic-write proof

_build_artifact_lineage_summary records file hash and sets artifact_atomic_write_verified=False. That is honest, but reports/operators may misread it as durable provenance.

Fix: Add explicit artifact_lineage_is_provenance_only=true and require writer manifest if atomic proof matters.

M-04: Hyperliquid book future timestamps are not explicitly blocked

Hyperliquid ingestor blocks stale timestamps but _book_is_stale checks age_ms > max_age_ms; if snapshot_ts_ms is in the future, age is negative and not stale.

Fix: Block future_book_timestamp when snapshot_ts_ms > now_ms + tolerance_ms.

M-05: NormalizedOrderBook treats price 1.0 as valid

Book level parser accepts 0 < price <= 1. For prediction markets, executable order price at exactly 1.0 is usually pathological and should be blocked unless explicitly allowed by venue constraints.

Fix: Use 0 < price < 1 for normalized execution evidence unless venue explicitly permits exact 1.0 and economics handles zero upside.

M-06: Docs include live credential env examples

The runbook includes credential variable names and live activation flow. Values are masked, so no confirmed leak, but the docs are operationally dangerous unless the “do not flip dry_run” warnings remain prominent and exact.

Fix: Move real-submit credential instructions into a separate “restricted live appendix” with explicit blocked status at top.

False Safety Claims

Claim / impression Why it is false or incomplete Evidence

“Real-submit mode remains gated by runtime-control-plane readiness” Executor only enforces runtime readiness when require_runtime_control_plane_readiness=True; default config is not mandatory. Preflight does not prove runtime recovery/heartbeat.
“CI green” No workflow runs or combined statuses were available for audited commit. I cannot confirm CI. Checked GitHub connector for commit statuses/runs.
“Fail-closed JSONL evidence” JSON syntax failures fail closed, but semantic type coercion can turn "false" into True and NaN/Inf into floats.
“Capability probe means ready” Static target adapter capabilities are declarations, not proof that runtime adapter, credentials, signer, heartbeat and recovery are operationally ready.
“Paper mode validates live path” Paper mode returns before complete submit-path validation. It can hide invalid token/side/limit cases.
“Pre-submit ledger solves idempotency” Ledger is good evidence, but accepted-then-timeout, missing ledger on restart, and recovery conflict cases are not fully proven.


Economic Evidence Risks

What is already strong

cross_venue_ev requires advisory-only source guardrails, exact equivalence, no runtime policy effect, fee provenance, quote freshness, positive after-cost edge and capacity. It rejects fallback/missing fee and stale quote evidence. This is the best-behaved part of the system, which is both pleasant and suspiciously rare.

Tests cover:

non-exact rows blocked,

fallback/missing fee blocked,

explicit unready fee provenance blocked,

stale/missing quote freshness blocked,

bool numeric fields rejected.


expected_value.py blocks missing fee/spread/adverse selection/capacity/quote freshness instead of treating them as zero-cost. The tests explicitly prove this.


Remaining risks

Risk Current state Required blocker / fix

Missing fee Cross-venue EV blocks fallback/missing fee. Expected-value tests block missing fee model. Keep this invariant. Add regression for fallback fee in all non-cross-venue EV rollups.
Missing spread Expected-value tests block missing spread cost. Add corrupted artifact fixture where spread_bps="", "NaN", bool. Expected missing_spread_cost or invalid_spread_cost.
Missing adverse selection Expected-value tests block missing adverse selection. Add negative/bool/NaN adverse selection fixtures. Expected missing_adverse_selection_cost or invalid_adverse_selection_cost.
Missing capacity EV blocks missing capacity. Cross-venue EV blocks missing/nonpositive capacity. Add capacity overstatement tests using shallow one-sided book and crossed book.
Stale quotes EV and cross-venue EV block stale/missing freshness. Add future timestamp blocker for Hyperliquid books and Polymarket snapshot timestamps.
Insufficient liquidity Normalized book depth exists, but capacity can be overstated if malformed volume/liquidity defaults to zero/empty without explicit blocker. Add insufficient_liquidity and liquidity_schema_missing counters.
No-data vs no-edge Cross-venue rollup distinguishes unavailable/blocked/positive after cost. Preserve this distinction in report summaries; never summarize 0 available as “0 edge” without no_ev_available_evidence.
Optimistic defaults Storage and some client parse paths default missing numeric data to zero. Replace with explicit missing/invalid evidence flags in reports.
Structural edge vs probability EV expected_value.py labels structural executable edge separately, not as probability EV. Good. Keep structural edge out of live policy until separate execution proof exists.


Live / Canary Readiness

Path table

Path Allowed / blocked Current gates Failure mode Tests Gap

Observe-only wrapper Allowed with caveats Forces live false, kill switch true, dry-run true, paper mode, force-block, clears Polymarket creds Reports can still be misread as readiness/profitability; artifact type coercion risk remains Wrapper has preflight logic Need functional process-cleanup test and artifact corruption tests
run_cycle paper Allowed only for simulation Defaults paper/dry-run/live disabled Paper executor can return before full payload validation Paper-mode executor test exists Add invalid paper payload regression
live_canary dry-run Allowed for smoke only live enabled, kill switch false, dry-run true, allowlist/dynamic checks, preflight Dry-run can pass while real submit runtime/recovery not ready Tests for dry-run status Add preflight artifact verifying runtime blockers even in dry-run
live_canary real submit Blocked Credentials, target runtime, signer/funder, risk caps, token/side/notional, pre-submit intent Runtime control plane optional; missing ledger clean; retry/idempotency unproven Tests cover many mocked executor blocks Need mandatory runtime readiness/recovery tests
Legacy adapter live path Blocked Executor blocks legacy_adapter_retired Factory still supports legacy, docs mention fallback selector Test exists for explicit legacy block Keep legacy unusable for real submit
Target adapter real path Blocked _assert_runtime_ready requires target runtime flag Static capabilities can be misread as readiness Capability/probe tests exist Need operational readiness distinction
Live smoke with dry_run=false Blocked unless explicit override Smoke refuses unless AI_SCREENER_ALLOW_LIVE_SMOKE=true Override is dangerous without runtime readiness proof Script guard exists Require separate signed readiness manifest before override accepted


Readiness verdicts

Observe-only readiness

Status: Allowed.

Blockers: Not for profitability or live readiness claims.

Evidence required to keep allowed:

observe wrapper preflight output,

no credential env vars in child process,

cycle artifact with execution_mode=paper, executor_dry_run=true, live_allowed=0,

rollup evidence_complete=true,

no malformed/skipped artifacts.



Paper readiness

Status: Limited / blocked for operator decisions.

Blockers:

JSONL semantic coercion,

paper early-return validation gap,

client schema drift defaults.


Evidence required to unblock:

strict JSONL read/write tests,

invalid paper payload tests,

corrupted artifact fixtures,

report summaries that distinguish no-data/no-edge/stale/incomplete economics.



Canary readiness

Status: Blocked.

Blockers:

mandatory runtime control plane missing,

missing-ledger recovery not blocker,

accepted-timeout idempotency unproven,

capability/readiness conflation,

no confirmed CI.


Evidence required to unblock:

live_canary dry_run=false must fail unless runtime control plane has healthy heartbeat and clean recovery,

pre-submit ledger recovered and reconciled,

fake exchange accepted-timeout test proving no duplicate submit,

canary evidence manifest validated with canary_authorized=false until separate human gate.



Live readiness

Status: Blocked.

Blockers: All canary blockers plus no production OOS profitability evidence and no durable open-order lifecycle proof.

Evidence required to unblock:

passing canary readiness,

multi-day observe evidence,

trusted after-cost EV with complete economics,

order lifecycle cancel/replace/cancel-all tests against safe mocks,

strict operator authorization gate,

CI green on lint/tests/secret scan/build/compileall.



Test Gaps

Area Current coverage Missing regression Fixture needed Expected blocker/reason

Real canary runtime readiness Tests block when readiness flag is manually true Real canary must require runtime CP by default mode=live_canary, dry_run=false, fake creds, no CP, injected submitter runtime_control_plane_missing
Missing pre-submit ledger Pending/malformed/submitted recovery tested Missing required ledger blocks restart Nonexistent pre_submit_intents.jsonl with real-submit config pre_submit_intent_recovery_store_missing
Accepted-then-timeout submit Not proven No duplicate post after uncertain submit Fake client accepts first post then raises timeout submit_acceptance_uncertain
Recovery conflict Writer detects duplicate/conflict Recovery detects conflicting fingerprints Ledger with same client_order_id, two fingerprints pre_submit_intent_recovery_conflicting_fingerprints
JSONL bool coercion InMemory only String bool rejected Decision journal JSONL with "live_allowed": "false" jsonl_invalid_bool
JSONL NaN/Inf Not covered Non-finite floats rejected on read/write ev: "NaN", capacity_notional: "Infinity" jsonl_nonfinite_float
Paper executor validation Valid paper request returns paper mode Invalid paper payload blocked Missing token, invalid side, missing limit token_id_missing, trade_side_invalid, limit_price_required
Empty allowlist Non-empty allowlist tested Empty allowlist blocks real live LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=()) market_allowlist_missing
Freshness mandatory Freshness works when enabled Real live forces freshness Live request with no timestamp freshness_timestamp_missing
Hyperliquid future book Stale books counted Future timestamp blocked l2Book time = now + 10min future_book_timestamp
Polymarket duplicate tokens Token parsing exists Duplicate tokens become blocker Gamma clobTokenIds=["a","a"] duplicate_clob_token_ids
Client schema drift Some invalid numeric parsing blocked Missing critical fields counted Market missing token/outcome metadata schema_miss:clob_token_ids
Secret scan Basic regex scanner exists Provider/bearer/artifact/log scan Fixtures with OpenAI/Anthropic/Bearer/API JSON scan fails
Observe script cleanup Process group cleanup code exists Child/grandchild killed on TERM Shell test spawning grandchild sleep no orphan processes
Artifact rollup corruption Rollup has skipped/missing fields logic Partial/malformed cycle artifacts fail strict Truncated cycle-*.json, missing marker skipped_artifact_files, nonzero exit


Security Findings

Confirmed

No real secrets were observed in fetched files. I did not have a full local checkout, so this is not a full-repo guarantee.

observe-only-cycle.sh explicitly unsets Polymarket credential/address variables in child process. Good.

live-canary-preflight.sh validates credential presence and signer/address consistency for real-submit mode. Good, but not enough for runtime readiness.

secret_scan.py exists and checks PEM private keys, GitHub tokens, Slack tokens, AWS access keys, and Polymarket hex private key env assignments.


Risks

Risk Severity Required fix

Secret scan pattern coverage too narrow High Add OpenAI, Anthropic, generic Bearer/JWT, Polymarket API JSON, entropy scan
Runtime ledger path can escape runtime dir High Restrict resolved ledger path to runtime_state_dir
Docs include live credential setup Medium Move to restricted appendix, keep blocked status prominent
Logs/artifacts not scanned by default Medium Add scripts/secret_scan.py artifacts logs --include-generated mode
Unsafe raw env fallback for numeric config Medium Strict parse all execution/risk knobs
CI status not confirmed Medium Add GitHub Actions for tests/ruff/compileall/secret-scan


Scalability and Maintenance Risks

Risk Assessment Fix

Artifact growth Observe defaults can create large artifact windows; cleanup exists conceptually, but retention enforcement was not proven. Add retention policy test and cleanup report artifact.
Runtime state separation runtime_state_dir exists, observe wrapper isolates storage, good. Ledger path override weakens this. Enforce path boundary.
Performance bottlenecks Full JSONL reads for storage/recovery can grow expensive. Add bounded indexes or compacted manifests for decision journal and pre-submit intents.
Schema evolution Many fields default to zero/empty; schema drift can be hidden. Versioned schema validators per artifact type.
Module boundaries Live execution, advisory EV, reports mostly separated. Some docs blur readiness/profitability. Add “runtime-policy prohibited” checks in report consumers.
Config sprawl Many env knobs with mixed strict/default parsing. Central typed config parser with severity: safety/economic/report-only.
Long-term support Heavy dataclasses and huge artifact payloads will become brittle. Add schema registry and property-based tests for artifacts.


Recommended Fix Plan

Phase 0: Immediate safety blockers

0.1 Force runtime control plane for real canary/live

File/function: src/live/polymarket_executor.py::execute_live_order

Exact change: For mode=="live_canary" and dry_run is False, unconditionally require runtime control plane and readiness blockers to be empty.

Regression test: test_real_canary_requires_runtime_control_plane_by_default

Acceptance criteria: Real submit path cannot call submitter unless CP exists and has no blockers.


0.2 Missing pre-submit ledger must block recovery

File/function: src/live/runtime_control_plane.py::recover_pre_submit_intents

Exact change: Add require_ledger_exists; return blocker pre_submit_intent_recovery_store_missing on missing file.

Regression test: test_recovery_blocks_missing_required_pre_submit_ledger

Acceptance criteria: Preflight and executor readiness fail on missing required ledger.


0.3 Empty allowlist blocks live

File/function: src/live/safe_adapter.py::evaluate_live_order

Exact change: Add config require_allowlist=True for live/canary; empty effective allowlist blocks.

Regression test: test_live_adapter_blocks_empty_allowlist_when_live_enabled

Acceptance criteria: No live path can treat empty allowlist as all-markets allowed.


Phase 1: Evidence integrity

1.1 Strict JSONL semantic parser

File/function: src/storage.py

Exact change: Replace bool(...), float(...), int(...) reconstruction with strict field parsers.

Regression test: test_jsonl_decision_journal_rejects_string_bool_and_nan

Acceptance criteria: String booleans and non-finite floats cannot enter decision journal.


1.2 Disable NaN JSON writes

File/function: all JSON artifact/JSONL writers

Exact change: json.dumps(..., allow_nan=False)

Regression test: fixture attempts to save NaN row.

Acceptance criteria: Write raises controlled storage/artifact error.


1.3 Recovery conflict validation

File/function: src/live/runtime_control_plane.py

Exact change: Validate all intent fingerprints per client ID during recovery.

Regression test: duplicate conflicting ledger rows.

Acceptance criteria: readiness blocker pre_submit_intent_recovery_conflicting_fingerprints.


Phase 2: Economic correctness

2.1 Preserve no-data vs no-edge in every report

File/function: src/reporting/cycle_artifacts.py, report generators

Exact change: Any zero EV count must carry explicit status: no_ev_rows, no_ev_available, no_positive_after_cost, or evidence_incomplete.

Regression test: artifact with missing EV fields.

Acceptance criteria: Report cannot summarize missing EV evidence as zero edge.


2.2 Future timestamp blocker

File/function: src/ingest/hyperliquid_outcome_ingestor.py::_book_is_stale

Exact change: Add future_book_timestamp blocker.

Regression test: future l2Book.time.

Acceptance criteria: future book never becomes executable evidence.


2.3 Duplicate token evidence blocker

File/function: src/clients/polymarket_client.py, src/live/polymarket_submitter.py

Exact change: Preserve duplicate token IDs and emit blocker.

Regression test: duplicate clobTokenIds.

Acceptance criteria: affected market cannot become live candidate.


Phase 3: Runtime/control-plane reliability

3.1 Accepted-timeout idempotency

File/function: src/live/polymarket_submitter.py, src/live/polymarket_executor.py

Exact change: On ambiguous submit failure, reconcile before retry; otherwise block.

Regression test: accepted-then-timeout fake client.

Acceptance criteria: no second submit without proof.


3.2 Ledger status sequencing

File/function: submitter ledger append functions and recovery reader

Exact change: Add intent_sequence, created_at_ns, run_id.

Regression test: out-of-order status rows.

Acceptance criteria: recovery blocks ambiguous order, never silently trusts last text row.


3.3 Paper validation parity

File/function: execute_live_order

Exact change: Validate token/side/limit/freshness before returning paper mode.

Regression test: invalid paper payload.

Acceptance criteria: paper report surfaces same blockers as live pre-submit validation where applicable.


Phase 4: Testing/CI hardening

4.1 Add CI workflow

File: .github/workflows/ci.yml

Exact change: Run:

python -m compileall src tests

ruff check .

pytest -q

python scripts/secret_scan.py src tests scripts docs deploy


Acceptance criteria: GitHub status exists for every PR and main commit.


4.2 Corrupted artifact fixture suite

File: tests/reporting/test_cycle_artifacts_corruption.py

Exact change: Fixtures for truncated JSON, missing required fields, invalid bools, duplicated cycles, partial writes.

Acceptance criteria: strict rollup nonzero exit or explicit blockers.


4.3 Process cleanup functional test

File: tests/deploy/test_observe_only_process_cleanup.py

Exact change: Spawn observe script wrapper with child/grandchild dummy process, send TERM.

Acceptance criteria: no child/grandchild remains.


Phase 5: Documentation/operator safety

5.1 Rewrite canary/live status

File: docs/runbooks/mvp-ops.md

Exact change: Top banner:

“Canary/live real submit is blocked until runtime control plane, recovery ledger, idempotency and CI gates pass.”


Regression test: docs grep test requiring blocked banner.

Acceptance criteria: docs cannot imply live readiness.


5.2 Split credential docs

File: docs/runbooks/live-credentials.md

Exact change: Move credential env setup out of general MVP ops runbook.

Acceptance criteria: default runbook remains paper/observe only.


Agent Action Plan

1. Patch src/live/polymarket_executor.py so live_canary + dry_run=false always requires RuntimeControlPlane and empty readiness_blockers.


2. Add executor test proving real canary blocks without runtime control plane by default.


3. Patch src/live/runtime_control_plane.py::recover_pre_submit_intents to block missing required ledger.


4. Add recovery tests for missing ledger and conflicting fingerprints.


5. Patch src/storage.py with strict bool/int/finite-float parsers and allow_nan=False.


6. Add tests/test_storage_jsonl_integrity.py with string bool, NaN, Inf and malformed schema fixtures.


7. Patch src/live/safe_adapter.py to require non-empty effective allowlist for live/canary.


8. Add safe-adapter regression for empty allowlist.


9. Move paper-mode return in execute_live_order after full payload validation.


10. Add invalid paper payload tests for token/side/limit.


11. Patch Hyperliquid timestamp handling with future_book_timestamp.


12. Add duplicate Polymarket token detection and blocker propagation.


13. Add accepted-then-timeout submit fake-client test and reconcile-before-retry behavior.


14. Expand scripts/secret_scan.py with provider key and artifact/log scan mode.


15. Add .github/workflows/ci.yml for compileall, ruff, pytest and secret scan.


16. Rewrite docs so canary/live is explicitly blocked until runtime, ledger, idempotency, economics and CI evidence all pass.



Bottom line: observe-only is usable as a research collector. Paper is usable as a simulation only after JSONL strictness is fixed. Canary/live is blocked. Not “slightly risky”, not “almost there”, not “let’s try one tiny order because humans enjoy learning via avoidable pain”. Blocked.
