#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

ARTIFACT_DIR="${AI_SCREENER_LOCAL_CI_ARTIFACT_DIR:-artifacts/local-ci}"
RUN_ID="${AI_SCREENER_LOCAL_CI_RUN_ID:-$(date -u +%Y%m%dT%H%M%SZ)-$(git rev-parse --short HEAD)}"
RUN_DIR="$ARTIFACT_DIR/$RUN_ID"
LOG_FILE="$RUN_DIR/audit-gates.log"
JSON_FILE="$RUN_DIR/manifest.json"
MD_FILE="$RUN_DIR/manifest.md"
SNAPSHOT_FILE="$RUN_DIR/money-readiness.json"
PYTHON_BIN="${PYTHON:-python3}"

export AI_SCREENER_LIVE_ENABLED=false
export AI_SCREENER_EXECUTOR_DRY_RUN=true
export AI_SCREENER_KILL_SWITCH=true
unset POLYMARKET_PRIVATE_KEY POLYMARKET_L1_PRIVATE_KEY POLYMARKET_TRADER_PRIVATE_KEY
unset POLYMARKET_API_KEY POLYMARKET_API_SECRET POLYMARKET_API_PASSPHRASE POLYMARKET_PASSPHRASE
unset AI_SCREENER_POLYMARKET_PRIVATE_KEY AI_SCREENER_POLYMARKET_API_KEY AI_SCREENER_POLYMARKET_API_SECRET
unset AI_SCREENER_POLYMARKET_API_PASSPHRASE AI_SCREENER_CLOB_API_KEY AI_SCREENER_CLOB_API_SECRET

mkdir -p "$RUN_DIR"

branch="$(git branch --show-current 2>/dev/null || true)"
sha="$(git rev-parse HEAD)"
short_sha="$(git rev-parse --short HEAD)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
python_version="$($PYTHON_BIN -c 'import sys; print(sys.version.replace("\n", " "))')"

status="passed"
exit_code=0
set +e
./scripts/audit_gates.sh >"$LOG_FILE" 2>&1
exit_code=$?
set -e
if [[ "$exit_code" -ne 0 ]]; then
  status="failed"
fi

money_status="not_run"
cycle_id=""
live_submit_attempts=""
executions_submitted=""
paper_authorized=""
live_authorized=""
if [[ -d data/observe/artifacts ]]; then
  set +e
  "$PYTHON_BIN" scripts/analyze_money_readiness_snapshot.py --artifacts-dir data/observe/artifacts --pretty >"$SNAPSHOT_FILE" 2>"$RUN_DIR/money-readiness.stderr"
  money_exit=$?
  set -e
  if [[ "$money_exit" -eq 0 ]]; then
    money_status="passed"
    read -r cycle_id live_submit_attempts executions_submitted paper_authorized live_authorized < <(
      "$PYTHON_BIN" - "$SNAPSHOT_FILE" <<'PY'
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
data = json.loads(p.read_text())
cycle_summary = data.get("cycle_summary", {})
cycle = cycle_summary.get("cycle_id") or data.get("latest_cycle_id") or ""
safety = data.get("safety", {})
print(
    cycle,
    cycle_summary.get("live_submit_attempts_in_cycle", ""),
    cycle_summary.get("executions_submitted", ""),
    safety.get("paper_execution_authorized", safety.get("paper_authorized", False)),
    safety.get("live_execution_authorized", safety.get("live_authorized", False)),
)
PY
    )
  else
    money_status="failed"
  fi
fi

finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

export LOCAL_CI_RUN_ID="$RUN_ID"
export LOCAL_CI_STATUS="$status"
export LOCAL_CI_EXIT_CODE="$exit_code"
export LOCAL_CI_STARTED_AT="$started_at"
export LOCAL_CI_FINISHED_AT="$finished_at"
export LOCAL_CI_BRANCH="$branch"
export LOCAL_CI_HEAD_SHA="$sha"
export LOCAL_CI_HEAD_SHORT_SHA="$short_sha"
export LOCAL_CI_PYTHON_VERSION="$python_version"
export LOCAL_CI_LOG_FILE="$LOG_FILE"
export LOCAL_CI_SNAPSHOT_FILE="$SNAPSHOT_FILE"
export LOCAL_CI_MONEY_STATUS="$money_status"
export LOCAL_CI_CYCLE_ID="$cycle_id"
export LOCAL_CI_LIVE_SUBMIT_ATTEMPTS="$live_submit_attempts"
export LOCAL_CI_EXECUTIONS_SUBMITTED="$executions_submitted"
export LOCAL_CI_PAPER_AUTHORIZED="$paper_authorized"
export LOCAL_CI_LIVE_AUTHORIZED="$live_authorized"

"$PYTHON_BIN" - "$JSON_FILE" <<'PY'
import json, os, pathlib, sys

money_status = os.environ["LOCAL_CI_MONEY_STATUS"]
manifest = {
    "schema_version": 1,
    "run_id": os.environ["LOCAL_CI_RUN_ID"],
    "status": os.environ["LOCAL_CI_STATUS"],
    "exit_code": int(os.environ["LOCAL_CI_EXIT_CODE"]),
    "started_at": os.environ["LOCAL_CI_STARTED_AT"],
    "finished_at": os.environ["LOCAL_CI_FINISHED_AT"],
    "repo": "ai-screener",
    "branch": os.environ["LOCAL_CI_BRANCH"],
    "head_sha": os.environ["LOCAL_CI_HEAD_SHA"],
    "head_short_sha": os.environ["LOCAL_CI_HEAD_SHORT_SHA"],
    "python_version": os.environ["LOCAL_CI_PYTHON_VERSION"],
    "commands": [
        {
            "command": "./scripts/audit_gates.sh",
            "exit_code": int(os.environ["LOCAL_CI_EXIT_CODE"]),
            "log": os.environ["LOCAL_CI_LOG_FILE"],
        },
    ],
    "money_readiness": {
        "status": money_status,
        "snapshot": os.environ["LOCAL_CI_SNAPSHOT_FILE"] if money_status == "passed" else "",
        "cycle_id": os.environ["LOCAL_CI_CYCLE_ID"],
        "live_submit_attempts_in_cycle": os.environ["LOCAL_CI_LIVE_SUBMIT_ATTEMPTS"],
        "executions_submitted": os.environ["LOCAL_CI_EXECUTIONS_SUBMITTED"],
        "paper_execution_authorized": os.environ["LOCAL_CI_PAPER_AUTHORIZED"],
        "live_execution_authorized": os.environ["LOCAL_CI_LIVE_AUTHORIZED"],
    },
    "safety_contract": {
        "live_submit_attempts_expected": "0 in observe/paper validation",
        "executions_submitted_expected": "0 in observe/paper validation",
        "runner_must_not_load_live_secrets": True,
        "local_ci_forces_live_disabled": True,
        "local_ci_forces_executor_dry_run": True,
        "local_ci_forces_kill_switch": True,
    },
}
path = pathlib.Path(sys.argv[1])
path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
PY

"$PYTHON_BIN" - "$JSON_FILE" "$MD_FILE" <<'PY'
import json, pathlib, sys
manifest = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
money = manifest["money_readiness"]
md = f"""# Local CI validation manifest

- Status: `{manifest['status']}`
- Branch: `{manifest['branch']}`
- HEAD: `{manifest['head_short_sha']}` / `{manifest['head_sha']}`
- Python: `{manifest['python_version']}`
- Started: `{manifest['started_at']}`
- Finished: `{manifest['finished_at']}`
- Audit gates log: `{manifest['commands'][0]['log']}`
- Money-readiness status: `{money['status']}`
- Money-readiness cycle: `{money['cycle_id']}`
- Live submit attempts in cycle: `{money['live_submit_attempts_in_cycle']}`
- Executions submitted: `{money['executions_submitted']}`
- Paper authorized: `{money['paper_execution_authorized']}`
- Live authorized: `{money['live_execution_authorized']}`
"""
pathlib.Path(sys.argv[2]).write_text(md, encoding="utf-8")
PY

echo "local_ci_manifest=$JSON_FILE"
echo "local_ci_markdown=$MD_FILE"
echo "local_ci_status=$status"

if [[ "$exit_code" -ne 0 ]]; then
  echo "audit gates failed; tailing log:" >&2
  tail -120 "$LOG_FILE" >&2 || true
fi

exit "$exit_code"
