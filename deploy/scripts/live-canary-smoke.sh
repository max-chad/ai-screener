#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${AI_SCREENER_PYTHON_BIN:-}"
if [[ -z "$PYTHON_BIN" ]]; then
  if [[ -x "$ROOT_DIR/.venv/bin/python" ]]; then
    PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
  elif [[ -x "/opt/ai-screener/.venv/bin/python" ]]; then
    PYTHON_BIN="/opt/ai-screener/.venv/bin/python"
  elif [[ -x "/opt/repos/ai-screener/.venv/bin/python" ]]; then
    PYTHON_BIN="/opt/repos/ai-screener/.venv/bin/python"
  elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python)"
  else
    echo "[smoke] ERROR: python not found in PATH" >&2
    exit 1
  fi
fi
export AI_SCREENER_PYTHON_BIN="$PYTHON_BIN"
export AI_SCREENER_EXECUTION_MODE="${AI_SCREENER_EXECUTION_MODE:-live_canary}"

echo "[smoke] python runtime: $PYTHON_BIN"

bash "$ROOT_DIR/deploy/scripts/live-canary-preflight.sh"

if [[ "${AI_SCREENER_EXECUTOR_DRY_RUN:-true}" == "false" && "${AI_SCREENER_ALLOW_LIVE_SMOKE:-false}" != "true" ]]; then
  echo "[smoke] ERROR: refusing live smoke with AI_SCREENER_EXECUTOR_DRY_RUN=false; set AI_SCREENER_ALLOW_LIVE_SMOKE=true to override" >&2
  exit 1
fi

RUN_ID="$(date +%s)"
STORAGE_DIR="${AI_SCREENER_STORAGE_DIR:-/tmp/ai-screener-canary-${RUN_ID}/storage}"
ARTIFACTS_DIR="${AI_SCREENER_ARTIFACTS_DIR:-/tmp/ai-screener-canary-${RUN_ID}/artifacts}"
CYCLE_ID="${AI_SCREENER_CYCLE_ID:-$RUN_ID}"
MARKET_LIMIT="${AI_SCREENER_MARKET_LIMIT:-25}"
CANARY_SMOKE_TIMEOUT_SECONDS="${AI_SCREENER_CANARY_SMOKE_TIMEOUT_SECONDS:-300}"

if ! [[ "$CANARY_SMOKE_TIMEOUT_SECONDS" =~ ^[1-9][0-9]*$ ]]; then
  echo "[smoke] ERROR: AI_SCREENER_CANARY_SMOKE_TIMEOUT_SECONDS must be a positive integer" >&2
  exit 1
fi
if ! command -v timeout >/dev/null 2>&1; then
  echo "[smoke] ERROR: timeout command not found in PATH" >&2
  exit 1
fi

export AI_SCREENER_STORAGE_DIR="$STORAGE_DIR"
export AI_SCREENER_ARTIFACTS_DIR="$ARTIFACTS_DIR"
export AI_SCREENER_CYCLE_ID="$CYCLE_ID"
export AI_SCREENER_MARKET_LIMIT="$MARKET_LIMIT"

mkdir -p "$STORAGE_DIR" "$ARTIFACTS_DIR"

echo "[smoke] running one canary cycle"
cycle_stderr="$(mktemp "${STORAGE_DIR}/live-canary-stderr.XXXXXX.log")"
set +e
RAW_OUTPUT="$(timeout --kill-after=5s "${CANARY_SMOKE_TIMEOUT_SECONDS}s" env PYTHONPATH=. "$PYTHON_BIN" -m src.run_cycle 2>"$cycle_stderr")"
cycle_status=$?
set -e
if [[ "$cycle_status" -eq 124 || "$cycle_status" -eq 137 ]]; then
  echo "[smoke] ERROR: run_cycle timed out after ${CANARY_SMOKE_TIMEOUT_SECONDS}s; fail-closed with live_submit_attempts=unknown executions_submitted=unknown executor_dry_run=unknown; stderr preserved at $cycle_stderr" >&2
  exit 124
fi
if [[ "$cycle_status" -ne 0 ]]; then
  echo "[smoke] ERROR: run_cycle failed with exit status $cycle_status; stderr preserved at $cycle_stderr" >&2
  exit "$cycle_status"
fi
rm -f "$cycle_stderr"
echo "[smoke] cycle output: $RAW_OUTPUT"

"$PYTHON_BIN" - <<'PY' "$RAW_OUTPUT" "$ARTIFACTS_DIR" "$CYCLE_ID"
import json
import sys
from pathlib import Path

payload = json.loads(sys.argv[1])
artifacts_dir = Path(sys.argv[2])
cycle_id = int(sys.argv[3])
artifact_path = artifacts_dir / f"cycle-{cycle_id}.json"

required = [
    'execution_mode',
    'executor_dry_run',
    'executor_max_live_submits_per_cycle',
    'executor_max_live_notional_per_cycle',
    'live_submit_attempts_in_cycle',
    'live_submit_notional_attempted',
    'executions_submitted',
    'executions_dry_run',
    'executions_blocked',
    'executions_side_blocked',
    'executions_cycle_cap_blocked',
    'live_allowed',
    'live_blocked',
]
missing = [k for k in required if k not in payload]
if missing:
    raise SystemExit(f"[smoke] missing keys in output: {missing}")

if payload['execution_mode'] != 'live_canary':
    raise SystemExit(f"[smoke] unexpected execution_mode={payload['execution_mode']}")

if not artifact_path.exists():
    raise SystemExit(f"[smoke] artifact not found: {artifact_path}")

print(f"[smoke] artifact path: {artifact_path}")
print("[smoke] smoke passed")
PY
