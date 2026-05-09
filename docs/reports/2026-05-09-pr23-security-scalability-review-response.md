# PR #23 security/scalability review response

Source review: `pr23_scalability_security_support_review.md` (`Verdict: Needs Work`).
Target PR: https://github.com/max-chad/ai-screener/pull/23

## Scope

This response closes the blocking safety/evidence items that can be addressed safely inside PR #23 while keeping the runtime in observe-only posture. It intentionally does not authorize live/canary trading.

Required runtime invariants remain:

- `execution_mode == paper`
- `executor_dry_run == true`
- `live_allowed == 0`
- `live_submit_attempts_in_cycle == 0`
- `executions_submitted == 0`

## Critical review mapping

- **A: CI Audit & Evidence** — addressed by adding a local reproducible audit gate (`scripts/audit_gates.sh`) and conservative secret scan (`scripts/secret_scan.py`). The gate runs diff whitespace checks, compileall, repo lint/test/build, and secret scanning.
- **B: Runtime state separation** — addressed by adding `AI_SCREENER_RUNTIME_STATE_DIR`, defaulting to `<storage_dir>/runtime`, and moving the default pre-submit intent ledger from artifacts (`artifacts/live/pre_submit_intents.jsonl`) into runtime state (`runtime/pre_submit_intents.jsonl`). Explicit `AI_SCREENER_PRE_SUBMIT_INTENT_PATH` still wins.
- **C: Intent ledger recovery locking** — addressed by introducing a shared/exclusive advisory file-lock helper and using it for pre-submit intent writes plus runtime recovery reads. Recovery now snapshots the ledger under a shared lock so it cannot parse a concurrently appended partial row as durable evidence.
- **D: Atomicity & completion markers** — addressed by writing `cycle-<id>.complete.json` only after the final cycle artifact is atomically written. New cycle summaries include `cycle_complete=true` and `cycle_completion_marker_path`; rollup loading skips current-schema artifacts whose marker is missing/invalid, whose marker name escapes the expected `cycle-<id>.complete.json` basename, whose marker checksum/byte count does not match the current artifact, or whose payload declares `cycle_complete=false`.
- **E: Artifact scale reduction** — deferred as a follow-up slice. The safe in-PR part is the completion marker/manifest-style checksum boundary; changing the large artifact payload format or compression in this PR would mix state-safety hardening with storage migration risk.

## Tests added/updated

- Runtime config defaults verify that pre-submit intent state defaults to `AI_SCREENER_RUNTIME_STATE_DIR/pre_submit_intents.jsonl`.
- Runtime control-plane recovery verifies shared-lock snapshot reads.
- Submitter pre-submit persistence verifies exclusive lock usage via the shared lock helper.
- Cycle-artifact rollup verifies incomplete/current-schema artifacts are skipped and completion marker files are not treated as cycle payloads.

## Premortem for the remaining closeout

Frame: six months from now PR #23 still failed despite this patch.

- **Most likely failure:** evidence text drifts again from code and operators rely on stale PR-body claims rather than the audit script output.
- **Most dangerous failure:** artifact completion markers are treated as proof of trading readiness rather than only proof of write atomicity, causing someone to skip separate economics/readiness gates.
- **Hidden assumption:** moving the ledger out of artifacts prevents all state loss. It only prevents artifact cleanup/rotation from deleting ledger state; it does not replace live/canary reconciliation.

Plan revisions from premortem:

- Keep `scripts/audit_gates.sh` as the reproducible closeout command and paste its exact output into PR #23.
- State explicitly that completion markers are an artifact-integrity guard, not a live-readiness signal.
- Keep artifact scale reduction in a separate PR unless it can be implemented as a manifest-only additive change with no reader migration.

## Follow-up backlog

- Artifact scale/storage: compression or manifest-first partial payload extraction for large observe artifacts.
- Live/canary readiness: continue to require separate recovery/reconciliation evidence and strict economics/readiness gates before any live capital.
