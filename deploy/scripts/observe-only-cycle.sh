#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

MODE="${1:-run}"

fail() {
  echo "[observe] ERROR: $1" >&2
  exit 1
}

choose_python() {
  if [[ -n "${AI_SCREENER_PYTHON_BIN:-}" ]]; then
    printf '%s\n' "$AI_SCREENER_PYTHON_BIN"
  elif [[ -x "$ROOT_DIR/.venv/bin/python" ]]; then
    printf '%s\n' "$ROOT_DIR/.venv/bin/python"
  elif [[ -x "/opt/ai-screener/.venv/bin/python" ]]; then
    printf '%s\n' "/opt/ai-screener/.venv/bin/python"
  elif [[ -x "/opt/repos/ai-screener/.venv/bin/python" ]]; then
    printf '%s\n' "/opt/repos/ai-screener/.venv/bin/python"
  elif command -v python >/dev/null 2>&1; then
    command -v python
  else
    fail "python not found in PATH"
  fi
}

require_positive_int() {
  local name="$1"
  local value="${!name:-}"
  if [[ ! "$value" =~ ^[0-9]+$ ]] || [[ "$value" -le 0 ]]; then
    fail "$name must be a positive integer (got: ${value:-<empty>})"
  fi
}

force_observe_only_env() {
  export AI_SCREENER_PYTHON_BIN="$(choose_python)"

  # Keep this collector independent from the live/canary runner.env profile. The
  # AI_SCREENER_OBSERVE_* knobs are the only intended overrides for this service.
  export AI_SCREENER_STORAGE_DIR="${AI_SCREENER_OBSERVE_STORAGE_DIR:-/var/lib/ai-screener-observe}"
  export AI_SCREENER_ARTIFACTS_DIR="${AI_SCREENER_OBSERVE_ARTIFACTS_DIR:-${AI_SCREENER_STORAGE_DIR}/artifacts}"
  export AI_SCREENER_MARKET_LIMIT="${AI_SCREENER_OBSERVE_MARKET_LIMIT:-500}"
  export AI_SCREENER_DISCOVERY_LIMIT="${AI_SCREENER_OBSERVE_DISCOVERY_LIMIT:-120000}"
  export AI_SCREENER_BOOK_PROBE_LIMIT="${AI_SCREENER_OBSERVE_BOOK_PROBE_LIMIT:-500}"
  export AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS="${AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS:-600}"
  export AI_SCREENER_HEARTBEAT_INTERVAL_SECONDS="$AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS"
  export AI_SCREENER_RELAXED_PAPER_DISCOVERY_ENABLED="${AI_SCREENER_OBSERVE_RELAXED_PAPER_DISCOVERY_ENABLED:-true}"
  export AI_SCREENER_RELAXED_PAPER_DISCOVERY_SCORE_THRESHOLD="${AI_SCREENER_OBSERVE_RELAXED_PAPER_DISCOVERY_SCORE_THRESHOLD:-0.60}"
  export AI_SCREENER_RELAXED_PAPER_DISCOVERY_MAX_OBSERVATIONS="${AI_SCREENER_OBSERVE_RELAXED_PAPER_DISCOVERY_MAX_OBSERVATIONS:-500}"

  # Hard safety overrides. These deliberately win over /etc/ai-screener/runner.env.
  export AI_SCREENER_LIVE_ENABLED=false
  export AI_SCREENER_KILL_SWITCH=true
  export AI_SCREENER_EXECUTOR_DRY_RUN=true
  export AI_SCREENER_EXECUTION_MODE=paper
  export AI_SCREENER_EXECUTOR_FORCE_BLOCK=true
  export AI_SCREENER_ALLOWED_MARKETS=""
  export AI_SCREENER_DYNAMIC_ALLOWLIST_SIZE=0
  export AI_SCREENER_AUTO_ALLOWLIST_SIZE=0
  export AI_SCREENER_EXECUTOR_MAX_LIVE_SUBMITS_PER_CYCLE=1
  export AI_SCREENER_EXECUTOR_MAX_LIVE_NOTIONAL_PER_CYCLE=1
  export AI_SCREENER_MAX_ORDER_NOTIONAL=1

  # Public market observation does not need private trading credentials. Drop
  # them from the child process environment so a config mistake cannot leak into
  # observe-only execution.
  unset POLYMARKET_API_KEY
  unset POLYMARKET_PRIVATE_KEY
  unset POLYMARKET_PASSPHRASE
  unset POLYMARKET_L1_PRIVATE_KEY
  unset POLYMARKET_TRADER_PRIVATE_KEY
  unset POLYMARKET_ADDRESS
  unset POLYMARKET_FUNDER_ADDRESS
  unset POLYMARKET_SIGNATURE_TYPE
  unset POLY_ADDRESS
  unset POLY_FUNDER_ADDRESS

  require_positive_int AI_SCREENER_MARKET_LIMIT
  require_positive_int AI_SCREENER_DISCOVERY_LIMIT
  require_positive_int AI_SCREENER_BOOK_PROBE_LIMIT
  require_positive_int AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS
}

print_effective_env() {
  "$AI_SCREENER_PYTHON_BIN" - <<'PY'
from __future__ import annotations

import json
import os

fields = (
    "AI_SCREENER_STORAGE_DIR",
    "AI_SCREENER_ARTIFACTS_DIR",
    "AI_SCREENER_MARKET_LIMIT",
    "AI_SCREENER_DISCOVERY_LIMIT",
    "AI_SCREENER_BOOK_PROBE_LIMIT",
    "AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS",
    "AI_SCREENER_HEARTBEAT_INTERVAL_SECONDS",
    "AI_SCREENER_RELAXED_PAPER_DISCOVERY_ENABLED",
    "AI_SCREENER_RELAXED_PAPER_DISCOVERY_SCORE_THRESHOLD",
    "AI_SCREENER_RELAXED_PAPER_DISCOVERY_MAX_OBSERVATIONS",
    "AI_SCREENER_LIVE_ENABLED",
    "AI_SCREENER_KILL_SWITCH",
    "AI_SCREENER_EXECUTOR_DRY_RUN",
    "AI_SCREENER_EXECUTION_MODE",
    "AI_SCREENER_EXECUTOR_FORCE_BLOCK",
    "AI_SCREENER_ALLOWED_MARKETS",
    "AI_SCREENER_DYNAMIC_ALLOWLIST_SIZE",
    "AI_SCREENER_AUTO_ALLOWLIST_SIZE",
    "AI_SCREENER_EXECUTOR_MAX_LIVE_SUBMITS_PER_CYCLE",
    "AI_SCREENER_EXECUTOR_MAX_LIVE_NOTIONAL_PER_CYCLE",
    "AI_SCREENER_MAX_ORDER_NOTIONAL",
)
secret_fields = (
    "POLYMARKET_API_KEY",
    "POLYMARKET_PRIVATE_KEY",
    "POLYMARKET_PASSPHRASE",
    "POLYMARKET_L1_PRIVATE_KEY",
    "POLYMARKET_TRADER_PRIVATE_KEY",
    "POLYMARKET_ADDRESS",
    "POLYMARKET_FUNDER_ADDRESS",
    "POLYMARKET_SIGNATURE_TYPE",
    "POLY_ADDRESS",
    "POLY_FUNDER_ADDRESS",
)

payload = {field: os.environ.get(field, "") for field in fields}
payload["credential_env_present_after_sanitization"] = [
    field for field in secret_fields if os.environ.get(field)
]
print(json.dumps(payload, sort_keys=True))
PY
}

preflight() {
  PYTHONPATH="$ROOT_DIR${PYTHONPATH:+:$PYTHONPATH}" "$AI_SCREENER_PYTHON_BIN" - <<'PY'
from __future__ import annotations

import json
import os
from src.run_cycle import load_config_from_env

cfg = load_config_from_env()
errors: list[str] = []
if cfg.enable_live:
    errors.append("enable_live must be false")
if not cfg.kill_switch:
    errors.append("kill_switch must be true")
if not cfg.executor_dry_run:
    errors.append("executor_dry_run must be true")
if cfg.execution_mode != "paper":
    errors.append(f"execution_mode must be paper (got {cfg.execution_mode!r})")
if not cfg.executor_force_block:
    errors.append("executor_force_block must be true")
if cfg.allowed_markets:
    errors.append("allowed_markets must be empty in observe-only mode")
if cfg.polymarket_api_key or cfg.polymarket_private_key or cfg.polymarket_passphrase or cfg.polymarket_l1_private_key:
    errors.append("private Polymarket credentials must not be present in observe-only child env")
if cfg.polymarket_address or cfg.polymarket_funder_address:
    errors.append("Polymarket trading addresses must not be present in observe-only child env")

payload = {
    "observe_preflight": "failed" if errors else "passed",
    "errors": errors,
    "storage_dir": str(cfg.storage_dir),
    "artifacts_dir": str(cfg.artifacts_dir),
    "market_limit": cfg.market_limit,
    "discovery_limit": cfg.discovery_limit,
    "book_probe_limit": cfg.book_probe_limit,
    "heartbeat_interval_seconds": int(os.environ["AI_SCREENER_HEARTBEAT_INTERVAL_SECONDS"]),
    "relaxed_paper_discovery_enabled": cfg.relaxed_paper_discovery_enabled,
    "relaxed_paper_discovery_score_threshold": cfg.relaxed_paper_discovery_score_threshold,
    "relaxed_paper_discovery_max_observations": cfg.relaxed_paper_discovery_max_observations,
    "execution_mode": cfg.execution_mode,
    "executor_dry_run": cfg.executor_dry_run,
    "enable_live": cfg.enable_live,
    "kill_switch": cfg.kill_switch,
    "executor_force_block": cfg.executor_force_block,
}
print(json.dumps(payload, sort_keys=True))
if errors:
    raise SystemExit(1)
PY
}

summarize_cycle_output() {
  local output_path="$1"
  [[ -f "$output_path" ]] || fail "cycle output not found: $output_path"
  "$AI_SCREENER_PYTHON_BIN" - "$output_path" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
data = json.loads(path.read_text())
fields = (
    "cycle_id",
    "scanned_hypotheses",
    "discovery_candidate_rows_seen",
    "discovery_usable_bundle_total",
    "discovery_book_probe_attempts",
    "proposed",
    "promoted",
    "monitored",
    "rejected",
    "advisory_forecast_probability_available_count",
    "ev_counterfactual_ev_positive_candidates",
    "forecast_gate_relaxation_score_positive_candidate_count",
    "forecast_gate_relaxation_strict_advisory_segment_count",
    "relaxed_paper_discovery_enabled",
    "relaxed_paper_discovery_selected_candidate_count",
    "relaxed_paper_discovery_incremental_observation_count",
    "relaxed_paper_discovery_shadow_pnl_observation_count",
    "shadow_pnl_observation_count",
    "shadow_markout_enriched_prior_observed_markout_count",
    "execution_mode",
    "executor_dry_run",
    "live_allowed",
    "live_submit_attempts_in_cycle",
    "executions_submitted",
    "guard_tripped",
)
summary = {field: data.get(field) for field in fields if field in data}
summary["observe_output_summarized"] = True
print(json.dumps(summary, sort_keys=True))
PY
}

emit_observe_heartbeat() {
  local output_path="$1"
  local child_pid="$2"
  local elapsed_seconds="$3"
  local cycle_stdout_bytes=0

  if [[ -f "$output_path" ]]; then
    cycle_stdout_bytes="$(wc -c < "$output_path")"
  fi

  AI_SCREENER_OBSERVE_HEARTBEAT_CHILD_PID="$child_pid" \
  AI_SCREENER_OBSERVE_HEARTBEAT_ELAPSED_SECONDS="$elapsed_seconds" \
  AI_SCREENER_OBSERVE_HEARTBEAT_STDOUT_BYTES="$cycle_stdout_bytes" \
    "$AI_SCREENER_PYTHON_BIN" - <<'PY'
from __future__ import annotations

import json
import os


def _bool_env(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


payload = {
    "observe_heartbeat": "running",
    "elapsed_seconds": int(os.environ["AI_SCREENER_OBSERVE_HEARTBEAT_ELAPSED_SECONDS"]),
    "child_pid": int(os.environ["AI_SCREENER_OBSERVE_HEARTBEAT_CHILD_PID"]),
    "cycle_stdout_bytes": int(os.environ["AI_SCREENER_OBSERVE_HEARTBEAT_STDOUT_BYTES"]),
    "market_limit": int(os.environ["AI_SCREENER_MARKET_LIMIT"]),
    "discovery_limit": int(os.environ["AI_SCREENER_DISCOVERY_LIMIT"]),
    "book_probe_limit": int(os.environ["AI_SCREENER_BOOK_PROBE_LIMIT"]),
    "storage_dir": os.environ["AI_SCREENER_STORAGE_DIR"],
    "artifacts_dir": os.environ["AI_SCREENER_ARTIFACTS_DIR"],
    "execution_mode": os.environ["AI_SCREENER_EXECUTION_MODE"],
    "executor_dry_run": _bool_env("AI_SCREENER_EXECUTOR_DRY_RUN"),
    "enable_live": _bool_env("AI_SCREENER_LIVE_ENABLED"),
    "kill_switch": _bool_env("AI_SCREENER_KILL_SWITCH"),
    "executor_force_block": _bool_env("AI_SCREENER_EXECUTOR_FORCE_BLOCK"),
}
print(json.dumps(payload, sort_keys=True))
PY
}

start_heartbeat_loop() {
  local output_path="$1"
  local child_pid="$2"
  (
    trap 'exit 0' TERM INT
    local start_epoch
    start_epoch="$(date +%s)"
    while kill -0 "$child_pid" 2>/dev/null; do
      sleep "$AI_SCREENER_HEARTBEAT_INTERVAL_SECONDS" || exit 0
      if kill -0 "$child_pid" 2>/dev/null; then
        local now_epoch
        now_epoch="$(date +%s)"
        emit_observe_heartbeat "$output_path" "$child_pid" "$((now_epoch - start_epoch))" >&2 || true
      fi
    done
  ) &
  OBSERVE_HEARTBEAT_PID="$!"
}

stop_heartbeat_loop() {
  local heartbeat_pid="$1"
  [[ -n "$heartbeat_pid" ]] || return 0
  kill "$heartbeat_pid" 2>/dev/null || true
  wait "$heartbeat_pid" 2>/dev/null || true
}

case "$MODE" in
  run|--run|"")
    force_observe_only_env
    mkdir -p "$AI_SCREENER_STORAGE_DIR" "$AI_SCREENER_ARTIFACTS_DIR"
    preflight >&2
    cycle_stdout="$(mktemp "${AI_SCREENER_STORAGE_DIR}/observe-cycle-stdout.XXXXXX.json")"
    env PYTHONPATH="$ROOT_DIR${PYTHONPATH:+:$PYTHONPATH}" "$AI_SCREENER_PYTHON_BIN" -m src.run_cycle \
      --storage-dir "$AI_SCREENER_STORAGE_DIR" \
      --artifacts-dir "$AI_SCREENER_ARTIFACTS_DIR" \
      --market-limit "$AI_SCREENER_MARKET_LIMIT" \
      --discovery-limit "$AI_SCREENER_DISCOVERY_LIMIT" \
      --book-probe-limit "$AI_SCREENER_BOOK_PROBE_LIMIT" \
      --execution-mode paper >"$cycle_stdout" &
    child_pid="$!"
    heartbeat_pid=""
    start_heartbeat_loop "$cycle_stdout" "$child_pid"
    heartbeat_pid="$OBSERVE_HEARTBEAT_PID"
    status=0
    wait "$child_pid" || status=$?
    stop_heartbeat_loop "$heartbeat_pid"
    if [[ "$status" -eq 0 ]]; then
      summarize_cycle_output "$cycle_stdout"
      rm -f "$cycle_stdout"
    else
      echo "[observe] run_cycle failed with exit status $status; stdout preserved at $cycle_stdout" >&2
      exit "$status"
    fi
    ;;
  --print-effective-env)
    force_observe_only_env
    print_effective_env
    ;;
  --preflight-only)
    force_observe_only_env
    preflight
    ;;
  --summarize-cycle-output)
    force_observe_only_env
    summarize_cycle_output "${2:-}"
    ;;
  --emit-heartbeat-once)
    force_observe_only_env
    emit_observe_heartbeat "${2:-}" "${3:-}" "${4:-}"
    ;;
  --help|-h)
    echo "Usage: $0 [--run|--print-effective-env|--preflight-only|--summarize-cycle-output PATH|--emit-heartbeat-once PATH CHILD_PID ELAPSED_SECONDS]"
    ;;
  *)
    fail "unknown mode: $MODE"
    ;;
esac
