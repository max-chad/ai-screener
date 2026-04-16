# Live market deployment plan (Polymarket) — from paper to small-capital canary

Goal: deploy the current system safely to test on real market data and then execute with very small capital.

Current baseline (important):
- Signal/discovery/validation/governance/regime/drift/reporting stack is ready and tested.
- `safe_adapter` currently decides allow/block only.
- There is no production order-router yet (no signed CLOB order submission).

So rollout must be:
1) paper trading in production runtime,
2) tiny-capital canary with hard caps,
3) gradual controlled scale.

---

## Phase 0 — deployment target and runtime

Objective: run a deterministic cycle worker on one stable host.

Infra choice (MVP):
- 1 Linux VM (2 vCPU / 4 GB RAM is enough), UTC timezone.
- process manager: systemd.
- persistent folder for artifacts: `/var/lib/ai-screener/`.

Deliverables:
- service user `ai-screener`.
- repo checkout and pinned Python env.
- cron/systemd timer for periodic cycle execution.

---

## Phase 1 — production paper trading first (no live orders)

Objective: run full pipeline against real Polymarket feeds, but do not place orders.

Code/ops requirements:
- Add a cycle runner entrypoint (`src/run_cycle.py`) that:
  - ingests markets,
  - runs scanner + coordinator,
  - writes decision journal and daily report artifact.
- Keep `LiveSafetyConfig(enabled=False, kill_switch=True)`.
- Persist journal to file-backed storage (JSONL/SQLite) instead of `InMemoryStorage`.

Success criteria (48h):
- stable cycle execution (no crashes),
- expected cadence (e.g. every 5 minutes),
- meaningful non-empty decision traces,
- daily degradation trigger summary available.

Rollback trigger:
- repeated cycle failure (>3 in a row) or malformed output schema.

---

## Phase 2 — implement real execution adapter (still dry-run capable)

Objective: add real order routing with strict fail-closed behavior.

Required implementation:
- New module: `src/live/polymarket_executor.py`
  - sign and submit CLOB orders,
  - idempotency key per decision,
  - timeout/retry policy,
  - explicit execution result model (`submitted/filled/rejected/error`).
- Keep `safe_adapter` as mandatory pre-gate before executor.
- Add `execution_mode` config:
  - `paper` (default),
  - `live_canary`.
- Add reconciliation task:
  - poll order status/fills,
  - record realized execution metrics for drift loop.

Security requirements:
- private key/API secrets only via env/secret manager.
- no secrets in repo, logs, exceptions.

Tests (must be green before canary):
- unit tests for signing/serialization,
- integration tests with mocked API responses,
- regression tests for fail-closed on malformed notional/market/token.

---

## Phase 3 — tiny-capital canary on real market

Objective: first money-on-chain execution with strict exposure limits.

Canary config (suggested):
- bankroll: $100.
- max order notional: $2.
- max total live exposure: $10.
- allowlist: 3–5 highly liquid markets only.
- 1 position per market family at a time.

Runtime policy:
- start with single run window (e.g. 2–4 hours/day).
- manual approval required to switch `execution_mode=live_canary`.
- auto-halt when any of:
  - hard/daily stop reached,
  - regime state = halt for N cycles,
  - drift score severe for N cycles,
  - execution error rate above threshold.

Canary graduation gates (minimum):
- >= 100 attempted decisions,
- zero safety violations,
- stable infra (no repeated restart loops),
- slippage/fees within expected envelope,
- post-mortem does not show concentrated degradation reason spike.

---

## Phase 4 — controlled scale

Objective: increase risk only after canary quality gates pass.

Scale steps:
- Step A: max order $3, total exposure $15.
- Step B: max order $5, total exposure $25.
- Step C: max order $8, total exposure $40.

Promotion rule:
- each step requires at least 3–5 days stable metrics + no safety incidents.

---

## Monitoring and alerting (required before live)

Track each cycle:
- proposed/monitor/reject/promote counts,
- live_allowed ratio,
- top degradation triggers,
- drift_score distribution,
- fill rate / reject rate / API error rate,
- realized slippage vs expected.

Alert immediately on:
- any fail-closed invariant breach,
- repeated `validation_missing`,
- non-finite values in runtime payloads,
- prolonged executor/API failures.

---

## Concrete next implementation tasks (small commits in current PR)

1. Add file-backed storage for decision journal (SQLite or JSONL).
2. Add `src/run_cycle.py` periodic worker entrypoint + config loading.
3. Add systemd service/timer templates under `deploy/systemd/`.
4. Add `src/live/polymarket_executor.py` with dry-run mode first.
5. Wire coordinator -> safe_adapter -> executor pipeline.
6. Add execution reconciliation + metrics snapshot.
7. Extend runbook with deployment commands and rollback playbook.

---

## Decision

Recommended now: proceed with Phase 1 immediately (production paper runtime), and implement Phase 2 in the same branch before first live capital.
