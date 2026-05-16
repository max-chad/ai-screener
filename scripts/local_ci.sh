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

mkdir -p "$RUN_DIR"

branch="$(git branch --show-current 2>/dev/null || true)"
sha="$(git rev-parse HEAD)"
short_sha="$(git rev-parse --short HEAD)"
remote_url="$(git remote get-url origin 2>/dev/null || true)"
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

"$PYTHON_BIN" - "$JSON_FILE" <<PY
import json, pathlib
manifest = {
    "schema_version": 1,
    "run_id": "$RUN_ID",
    "status": "$status",
    "exit_code": $exit_code,
    "started_at": "$started_at",
    "finished_at": "$finished_at",
    "repo": "ai-screener",
    "branch": "$branch",
    "head_sha": "$sha",
    "head_short_sha": "$short_sha",
    "remote_url": "$remote_url",
    "python_version": "$python_version",
    "commands": [
        {"command": "./scripts/audit_gates.sh", "exit_code": $exit_code, "log": "$LOG_FILE"},
    ],
    "money_readiness": {
        "status": "$money_status",
        "snapshot": "$SNAPSHOT_FILE" if "$money_status" == "passed" else "",
        "cycle_id": "$cycle_id",
        "live_submit_attempts_in_cycle": "$live_submit_attempts",
        "executions_submitted": "$executions_submitted",
        "paper_execution_authorized": "$paper_authorized",
        "live_execution_authorized": "$live_authorized",
    },
    "safety_contract": {
        "live_submit_attempts_expected": "0 in observe/paper validation",
        "executions_submitted_expected": "0 in observe/paper validation",
        "runner_must_not_load_live_secrets": True,
    },
}
path = pathlib.Path("$JSON_FILE")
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
