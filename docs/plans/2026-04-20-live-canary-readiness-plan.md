# Live Canary Readiness Implementation Plan

> **For Hermes:** Use `subagent-driven-development` to execute this plan task-by-task.

**Goal:** Close the remaining launch blockers for the Polymarket live-canary path so we can run `$1`-capped preflight/smoke/canary with grounded evidence.

**Architecture:** Keep the current signed-order implementation, but harden three boundaries separately: (1) runtime/preflight/smoke correctness, (2) submitter/executor signed-order test coverage, and (3) `run_cycle` integration + live evidence accounting. Then run repo validation and on-host canary gates in order.

**Tech Stack:** Python, pytest, bash deploy scripts, Polymarket CLOB signed orders, OpenClaw branch/PR flow.

---

## Task 1: Lock the smoke/preflight runtime path

**Objective:** Make sure smoke/preflight run against the intended project/runtime Python and fail early on signer/env mismatches.

**Files:**
- Modify: `deploy/scripts/live-canary-smoke.sh`
- Verify only if needed: `deploy/scripts/live-canary-preflight.sh`

**Steps:**
1. Preserve the explicit `AI_SCREENER_PYTHON_BIN` / venv auto-detection path in `live-canary-smoke.sh`.
2. Ensure both the one-shot cycle run and the artifact-validation inline Python use the same resolved interpreter.
3. Verify preflight still checks:
   - `POLYMARKET_L1_PRIVATE_KEY`
   - `POLY_ADDRESS`
   - signer/address derivation match
   - `POLYMARKET_PASSPHRASE`
   - `py_clob_client` import through the same runtime Python.
4. Keep the script output evidence-based (`[smoke] python runtime: ...`, artifact path, `smoke passed`).

**Verification commands:**
- `bash deploy/scripts/live-canary-preflight.sh` with intentionally bad env -> expected FAIL
- `bash deploy/scripts/live-canary-smoke.sh` in dry-run env -> expected artifact + `smoke passed`

---

## Task 2: Finish signed-order executor/submitter coverage

**Objective:** Make signed-order submission auditable and fail-closed under auth/payload/reconcile edge cases.

**Files:**
- Modify: `src/live/polymarket_submitter.py`
- Modify: `src/live/polymarket_executor.py`
- Test: `tests/live/test_polymarket_executor.py`
- Add test if justified: `tests/live/test_polymarket_submitter.py`

**Steps:**
1. Add/confirm RED→GREEN tests for:
   - signer/funder split handling
   - L1 signer key requirement
   - idempotency header propagation
   - auth header presence and raw private-key header absence
   - submit retry on transient requester failure
   - reconcile error preserving `submitted=True`
   - invalid or missing `token_id` / `side` / `notional` blocking before submit
2. If test readability is suffering in `tests/live/test_polymarket_executor.py`, split submitter-only coverage into a new file.
3. Keep machine-readable statuses/reasons stable for artifact consumers.

**Verification commands:**
- `pytest -q tests/live/test_polymarket_executor.py`
- `pytest -q tests/live/test_polymarket_submitter.py` if created

---

## Task 3: Tighten `run_cycle` integration and live evidence

**Objective:** Ensure `run_cycle` passes valid signed-order inputs to execution and exposes evidence needed for preflight/smoke/canary diagnosis.

**Files:**
- Modify only if needed: `src/run_cycle.py`
- Test: `tests/test_run_cycle.py`

**Steps:**
1. Add RED→GREEN coverage that `run_cycle` propagates/clamps execution metadata correctly:
   - `token_id`
   - `trade_side`
   - `order_notional`
   - execution counters and reason counts.
2. Add/confirm at least one regression test proving over-cap scanner notionals are clamped before execution.
3. Add/confirm integration coverage that malformed execution inputs are counted deterministically (`token_id_missing`, `trade_side_invalid`, cycle/notional caps).
4. Keep artifact summary keys required by `live-canary-smoke.sh` stable.

**Verification commands:**
- `pytest -q tests/test_run_cycle.py`

---

## Task 4: Run controller-side validation and commit in logical slices

**Objective:** Ground progress in the controller workspace and avoid summary drift.

**Files:**
- Verify repo tree and git only

**Steps:**
1. Run OpenClaw repo-configured checks from `/etc/openclaw/repos.yaml` for compliance:
   - lint
   - test
   - build
2. Then run real validation gates because the repo-configured checks are placeholders:
   - targeted pytest packs from Tasks 1–3
   - full `pytest -q`
3. Review `git status --short` and `git log --oneline -n 5` in the controller workspace.
4. Commit logical slices to the current PR branch.

**Verification commands:**
- `git status --short --branch`
- `pytest -q`

---

## Task 5: Runtime update and live-canary proof

**Objective:** Validate the actual host/runtime path with `$1` caps before reporting readiness.

**Files:**
- Runtime env under `/etc/ai-screener/runner.env`
- Runtime checkout `/opt/ai-screener` if deploy sync is needed

**Steps:**
1. Source env explicitly for manual runs:
   - `set -a; source /etc/ai-screener/runner.env; set +a`
2. Confirm effective caps and live-canary mode (`$1` order/cycle profile).
3. Run, in order:
   - `deploy/scripts/live-canary-preflight.sh`
   - `deploy/scripts/live-canary-smoke.sh`
   - one real canary cycle / timer-backed observation window
4. Validate with evidence, not just exit codes:
   - fresh artifact file
   - summary JSON fields present
   - execution counters sensible
   - guard not tripped
   - dominant blocker reason identified if submits still do not happen.

**Verification commands:**
- `journalctl -u ai-screener-cycle.service -n 100 --no-pager`
- inspect fresh `cycle-*.json`

---

## Execution order

1. Task 1 and Task 2 can proceed in parallel.
2. Task 3 starts after Task 2 test surface is stable.
3. Task 4 runs after all code/test edits land.
4. Task 5 runs only after Task 4 is green.

## Done criteria

- Signed-order path is covered by deterministic tests.
- Smoke/preflight use the intended runtime Python.
- `pytest -q` passes in the controller workspace.
- `$1`-capped preflight/smoke/canary produce fresh artifacts and a grounded blocker/readiness report.
