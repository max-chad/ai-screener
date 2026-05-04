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

RUN_ID="$(date +%s)"
STORAGE_DIR="${AI_SCREENER_STORAGE_DIR:-/tmp/ai-screener-canary-${RUN_ID}/storage}"
ARTIFACTS_DIR="${AI_SCREENER_ARTIFACTS_DIR:-/tmp/ai-screener-canary-${RUN_ID}/artifacts}"
CYCLE_ID="${AI_SCREENER_CYCLE_ID:-$RUN_ID}"
MARKET_LIMIT="${AI_SCREENER_MARKET_LIMIT:-25}"
PREFLIGHT_ARTIFACTS_DIR="${AI_SCREENER_PREFLIGHT_ARTIFACTS_DIR:-$ARTIFACTS_DIR}"
PREFLIGHT_ID="${AI_SCREENER_PREFLIGHT_ID:-$CYCLE_ID}"
SAFE_PREFLIGHT_ID="$(printf '%s' "$PREFLIGHT_ID" | tr -c '[:alnum:]_.-' '_')"
REQUIRED_PREFLIGHT_ARTIFACT="${AI_SCREENER_REQUIRED_PREFLIGHT_ARTIFACT:-$PREFLIGHT_ARTIFACTS_DIR/preflight-${SAFE_PREFLIGHT_ID}.json}"

export AI_SCREENER_STORAGE_DIR="$STORAGE_DIR"
export AI_SCREENER_ARTIFACTS_DIR="$ARTIFACTS_DIR"
export AI_SCREENER_CYCLE_ID="$CYCLE_ID"
export AI_SCREENER_MARKET_LIMIT="$MARKET_LIMIT"
export AI_SCREENER_PREFLIGHT_ARTIFACTS_DIR="$PREFLIGHT_ARTIFACTS_DIR"
export AI_SCREENER_PREFLIGHT_ID="$PREFLIGHT_ID"
export AI_SCREENER_REQUIRED_PREFLIGHT_ARTIFACT="$REQUIRED_PREFLIGHT_ARTIFACT"

mkdir -p "$STORAGE_DIR" "$ARTIFACTS_DIR" "$PREFLIGHT_ARTIFACTS_DIR"

bash "$ROOT_DIR/deploy/scripts/live-canary-preflight.sh"

if [[ "${AI_SCREENER_EXECUTOR_DRY_RUN:-true}" == "false" && "${AI_SCREENER_ALLOW_LIVE_SMOKE:-false}" != "true" ]]; then
  echo "[smoke] ERROR: refusing live smoke with AI_SCREENER_EXECUTOR_DRY_RUN=false; set AI_SCREENER_ALLOW_LIVE_SMOKE=true to override" >&2
  exit 1
fi

echo "[smoke] running one canary cycle"
RAW_OUTPUT="$(PYTHONPATH=. "$PYTHON_BIN" -m src.run_cycle)"
echo "[smoke] cycle output: $RAW_OUTPUT"

"$PYTHON_BIN" - <<'PY' "$RAW_OUTPUT" "$ARTIFACTS_DIR" "$CYCLE_ID"
import json
import os
import sys
from pathlib import Path

payload = json.loads(sys.argv[1])
artifacts_dir = Path(sys.argv[2])
cycle_id = int(sys.argv[3])
artifact_path = artifacts_dir / f"cycle-{cycle_id}.json"

required = [
    'execution_mode',
    'executor_dry_run',
    'target_adapter_runtime_enabled',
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
    'promoted_live_allow_rate',
    'allowlist_block_market_counts',
    'allowlist_block_top_markets',
]
missing = [k for k in required if k not in payload]
if missing:
    raise SystemExit(f"[smoke] missing keys in output: {missing}")

if payload['execution_mode'] != 'live_canary':
    raise SystemExit(f"[smoke] unexpected execution_mode={payload['execution_mode']}")

if not artifact_path.exists():
    raise SystemExit(f"[smoke] artifact not found: {artifact_path}")

artifact_payload = json.loads(artifact_path.read_text(encoding='utf-8'))
artifact_missing = [k for k in required if k not in artifact_payload]
if artifact_missing:
    raise SystemExit(f"[smoke] missing keys in artifact: {artifact_missing}")

for key in ('target_adapter_runtime_enabled',):
    if artifact_payload[key] != payload[key]:
        raise SystemExit(
            f"[smoke] artifact key mismatch: {key} output={payload[key]!r} artifact={artifact_payload[key]!r}"
        )

preflight_artifact_raw = os.getenv('AI_SCREENER_REQUIRED_PREFLIGHT_ARTIFACT', '').strip()
if preflight_artifact_raw:
    preflight_artifact_path = Path(preflight_artifact_raw)
    if not preflight_artifact_path.exists():
        raise SystemExit(f"[smoke] preflight artifact not found: {preflight_artifact_path}")
    preflight_payload = json.loads(preflight_artifact_path.read_text(encoding='utf-8'))
    preflight_required = [
        'schema_version',
        'advisory_only',
        'not_for_runtime_policy',
        'mode',
        'stage',
        'target_adapter_runtime_enabled',
        'operationally_ready',
        'blockers',
    ]
    preflight_missing = [k for k in preflight_required if k not in preflight_payload]
    if preflight_missing:
        raise SystemExit(f"[smoke] preflight artifact missing keys: {preflight_missing}")
    if preflight_payload['schema_version'] != 1:
        raise SystemExit(
            f"[smoke] unsupported preflight artifact schema_version={preflight_payload['schema_version']!r}"
        )
    if preflight_payload['advisory_only'] is not True or preflight_payload['not_for_runtime_policy'] is not True:
        raise SystemExit("[smoke] preflight artifact must be advisory-only evidence")
    if preflight_payload['mode'] != 'target_ready':
        raise SystemExit(f"[smoke] unexpected preflight artifact mode={preflight_payload['mode']!r}")
    if not isinstance(preflight_payload['blockers'], list):
        raise SystemExit("[smoke] preflight artifact blockers must be a list")
    if not bool(preflight_payload['operationally_ready']):
        raise SystemExit(
            "[smoke] preflight artifact not operationally ready: "
            f"blockers={preflight_payload.get('blockers', [])!r}"
        )
    preflight_target_runtime = preflight_payload.get('target_adapter_runtime_enabled')
    if preflight_target_runtime != payload['target_adapter_runtime_enabled']:
        raise SystemExit(
            "[smoke] preflight artifact target_adapter_runtime_enabled mismatch: "
            f"output={payload['target_adapter_runtime_enabled']!r} "
            f"preflight={preflight_target_runtime!r}"
        )
    print(f"[smoke] preflight artifact: {preflight_artifact_path}")

manifest_raw = os.getenv('AI_SCREENER_CANARY_EVIDENCE_MANIFEST', '').strip()
manifest_path = Path(manifest_raw) if manifest_raw else artifacts_dir / f"canary-evidence-{cycle_id}.json"
manifest_path.parent.mkdir(parents=True, exist_ok=True)
manifest_payload = {
    'schema_version': 1,
    'advisory_only': True,
    'not_for_runtime_policy': True,
    'cycle_id': cycle_id,
    'execution_mode': payload['execution_mode'],
    'executor_dry_run': bool(payload['executor_dry_run']),
    'target_adapter_runtime_enabled': bool(payload['target_adapter_runtime_enabled']),
    'preflight_operationally_ready': bool(preflight_payload['operationally_ready']),
    'preflight_blockers': list(preflight_payload['blockers']),
    'preflight_artifact_path': str(preflight_artifact_path),
    'cycle_artifact_path': str(artifact_path),
    'cycle_artifact_validated': True,
    'preflight_artifact_validated': True,
}
manifest_path.write_text(json.dumps(manifest_payload, sort_keys=True) + '\n', encoding='utf-8')
print(f"[smoke] evidence manifest: {manifest_path}")
print(f"[smoke] artifact path: {artifact_path}")
print("[smoke] smoke passed")
PY
