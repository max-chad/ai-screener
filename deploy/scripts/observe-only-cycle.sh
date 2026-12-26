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

require_positive_int_value() {
  local name="$1"
  local value="$2"
  if [[ ! "$value" =~ ^[0-9]+$ ]] || [[ "$value" -le 0 ]]; then
    fail "$name must be a positive integer (got: ${value:-<empty>})"
  fi
}

require_nonnegative_int() {
  local name="$1"
  local value="${!name:-}"
  require_nonnegative_int_value "$name" "$value"
}

require_nonnegative_int_value() {
  local name="$1"
  local value="$2"
  if [[ ! "$value" =~ ^[0-9]+$ ]]; then
    fail "$name must be a non-negative integer (got: ${value:-<empty>})"
  fi
}

require_positive_float() {
  local name="$1"
  local value="${!name:-}"
  require_positive_float_value "$name" "$value"
}

require_positive_float_value() {
  local name="$1"
  local value="$2"
  if ! python3 - "$name" "$value" <<'PY'
import math
import sys
name, raw = sys.argv[1], sys.argv[2]
try:
    value = float(raw)
except ValueError:
    raise SystemExit(1)
if not math.isfinite(value) or value <= 0.0:
    raise SystemExit(1)
PY
  then
    fail "$name must be a positive finite float (got: ${value:-<empty>})"
  fi
}

json_escape() {
  "$AI_SCREENER_PYTHON_BIN" - "$1" <<'PY'
from __future__ import annotations

import json
import sys

print(json.dumps(sys.argv[1]))
PY
}

emit_busy_skip() {
  local lock_dir="$1"
  local owner_pid="${2:-}"
  local escaped_lock_dir
  local escaped_owner_pid
  escaped_lock_dir="$(json_escape "$lock_dir")"
  escaped_owner_pid="$(json_escape "$owner_pid")"
  printf '%s\n' "{\"observe_run_skipped\":true,\"reason\":\"skipped_due_to_active_observe\",\"lock_dir\":${escaped_lock_dir},\"owner_pid\":${escaped_owner_pid}}"
}

read_lock_owner_pid() {
  local owner_file="$1.owner"
  if [[ -f "$owner_file" ]]; then
    local owner_pid=""
    IFS= read -r owner_pid <"$owner_file" || true
    printf '%s\n' "$owner_pid"
  fi
}

write_lock_owner() {
  local lock_path="$1"
  printf '%s\n' "$$" >"$lock_path.owner"
  date -u +%Y-%m-%dT%H:%M:%SZ >"$lock_path.created_at"
}

acquire_observe_lock() {
  command -v flock >/dev/null 2>&1 || fail "flock not found in PATH"
  observe_lock_path="${AI_SCREENER_OBSERVE_LOCK_PATH:-${AI_SCREENER_STORAGE_DIR}/.observe-only-cycle.lock}"
  exec {observe_lock_fd}>"$observe_lock_path"
  if flock -n "$observe_lock_fd"; then
    write_lock_owner "$observe_lock_path"
    return 0
  fi

  local owner_pid
  owner_pid="$(read_lock_owner_pid "$observe_lock_path")"
  emit_busy_skip "$observe_lock_path" "$owner_pid"
  exit 0
}

release_observe_lock() {
  if [[ -n "${observe_lock_path:-}" && -n "${observe_lock_fd:-}" ]]; then
    local owner_pid
    owner_pid="$(read_lock_owner_pid "$observe_lock_path")"
    if [[ "$owner_pid" == "$$" ]]; then
      rm -f "$observe_lock_path.owner" "$observe_lock_path.created_at"
    fi
    flock -u "$observe_lock_fd" 2>/dev/null || true
    eval "exec ${observe_lock_fd}>&-" || true
  fi
}

force_observe_only_env() {
  export AI_SCREENER_PYTHON_BIN="$(choose_python)"

  # Keep this collector independent from the live/canary runner.env profile. The
  # AI_SCREENER_OBSERVE_* knobs are the only intended overrides for this service.
  export AI_SCREENER_STORAGE_DIR="${AI_SCREENER_OBSERVE_STORAGE_DIR:-/var/lib/ai-screener-observe}"
  export AI_SCREENER_ARTIFACTS_DIR="${AI_SCREENER_OBSERVE_ARTIFACTS_DIR:-${AI_SCREENER_STORAGE_DIR}/artifacts}"
  export AI_SCREENER_MARKET_LIMIT="${AI_SCREENER_OBSERVE_MARKET_LIMIT:-1000}"
  export AI_SCREENER_DISCOVERY_LIMIT="${AI_SCREENER_OBSERVE_DISCOVERY_LIMIT:-240000}"
  export AI_SCREENER_BOOK_PROBE_LIMIT="${AI_SCREENER_OBSERVE_BOOK_PROBE_LIMIT:-2000}"
  export AI_SCREENER_BOOK_PROBE_CHUNK_SIZE="${AI_SCREENER_OBSERVE_BOOK_PROBE_CHUNK_SIZE:-200}"
  export AI_SCREENER_BOOK_PROBE_CHUNK_SLEEP_SECONDS="${AI_SCREENER_OBSERVE_BOOK_PROBE_CHUNK_SLEEP_SECONDS:-0.05}"
  export AI_SCREENER_DECISION_JOURNAL_HISTORY_LIMIT="${AI_SCREENER_OBSERVE_DECISION_JOURNAL_HISTORY_LIMIT:-10000}"
  export AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS="${AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS:-600}"
  export AI_SCREENER_HEARTBEAT_INTERVAL_SECONDS="$AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS"
  export AI_SCREENER_HYPERLIQUID_OBSERVE_ENABLED="${AI_SCREENER_OBSERVE_HYPERLIQUID_OBSERVE_ENABLED:-true}"
  export AI_SCREENER_HYPERLIQUID_PROBABILITY_ENABLED="${AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_ENABLED:-false}"
  export AI_SCREENER_HYPERLIQUID_PROBABILITY_COMPARISON_ENABLED="${AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_COMPARISON_ENABLED:-false}"
  export AI_SCREENER_HYPERLIQUID_PROBABILITY_COMPARISON_UNCERTAINTY_MARGIN_BPS="${AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_COMPARISON_UNCERTAINTY_MARGIN_BPS:-0}"
  export AI_SCREENER_HYPERLIQUID_PROBABILITY_SPOT_PRICE="${AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_SPOT_PRICE:-}"
  export AI_SCREENER_HYPERLIQUID_PROBABILITY_SPOT_PRICE_SOURCE="${AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_SPOT_PRICE_SOURCE:-explicit_input}"
  export AI_SCREENER_HYPERLIQUID_PROBABILITY_ANNUALIZED_VOLATILITY="${AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_ANNUALIZED_VOLATILITY:-}"
  export AI_SCREENER_HYPERLIQUID_PROBABILITY_ANNUALIZED_VOLATILITY_SOURCE="${AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_ANNUALIZED_VOLATILITY_SOURCE:-explicit_input}"
  export AI_SCREENER_HYPERLIQUID_PROBABILITY_NOW_TS_UTC="${AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_NOW_TS_UTC:-}"
  export AI_SCREENER_HYPERLIQUID_PROBABILITY_NOW_TS_UTC_SOURCE="${AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_NOW_TS_UTC_SOURCE:-cycle_started_at}"
  export AI_SCREENER_HYPERLIQUID_PROBABILITY_DRIFT="${AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_DRIFT:-0}"
  export AI_SCREENER_HYPERLIQUID_PROBABILITY_DRIFT_SOURCE="${AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_DRIFT_SOURCE:-default_zero_drift}"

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
  require_positive_int AI_SCREENER_BOOK_PROBE_CHUNK_SIZE
  require_positive_float AI_SCREENER_BOOK_PROBE_CHUNK_SLEEP_SECONDS
  require_positive_int AI_SCREENER_DECISION_JOURNAL_HISTORY_LIMIT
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
    "AI_SCREENER_BOOK_PROBE_CHUNK_SIZE",
    "AI_SCREENER_BOOK_PROBE_CHUNK_SLEEP_SECONDS",
    "AI_SCREENER_DECISION_JOURNAL_HISTORY_LIMIT",
    "AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS",
    "AI_SCREENER_HEARTBEAT_INTERVAL_SECONDS",
    "AI_SCREENER_HYPERLIQUID_OBSERVE_ENABLED",
    "AI_SCREENER_HYPERLIQUID_PROBABILITY_ENABLED",
    "AI_SCREENER_HYPERLIQUID_PROBABILITY_COMPARISON_ENABLED",
    "AI_SCREENER_HYPERLIQUID_PROBABILITY_COMPARISON_UNCERTAINTY_MARGIN_BPS",
    "AI_SCREENER_HYPERLIQUID_PROBABILITY_SPOT_PRICE",
    "AI_SCREENER_HYPERLIQUID_PROBABILITY_SPOT_PRICE_SOURCE",
    "AI_SCREENER_HYPERLIQUID_PROBABILITY_ANNUALIZED_VOLATILITY",
    "AI_SCREENER_HYPERLIQUID_PROBABILITY_ANNUALIZED_VOLATILITY_SOURCE",
    "AI_SCREENER_HYPERLIQUID_PROBABILITY_NOW_TS_UTC",
    "AI_SCREENER_HYPERLIQUID_PROBABILITY_NOW_TS_UTC_SOURCE",
    "AI_SCREENER_HYPERLIQUID_PROBABILITY_DRIFT",
    "AI_SCREENER_HYPERLIQUID_PROBABILITY_DRIFT_SOURCE",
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
    "book_probe_chunk_size": cfg.book_probe_chunk_size,
    "book_probe_chunk_sleep_seconds": cfg.book_probe_chunk_sleep_seconds,
    "decision_journal_history_limit": cfg.decision_journal_history_limit,
    "execution_mode": cfg.execution_mode,
    "executor_dry_run": cfg.executor_dry_run,
    "enable_live": cfg.enable_live,
    "kill_switch": cfg.kill_switch,
    "executor_force_block": cfg.executor_force_block,
    "heartbeat_interval_seconds": int(os.environ["AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS"]),
}
print(json.dumps(payload, sort_keys=True))
if errors:
    raise SystemExit(1)
PY
}

emit_heartbeat() {
  local stdout_path="$1"
  local child_pid="$2"
  local elapsed_seconds="$3"
  "$AI_SCREENER_PYTHON_BIN" - "$stdout_path" "$child_pid" "$elapsed_seconds" >&2 <<'PY'
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def env_bool(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str) -> int:
    return int(os.environ[name])


stdout_path = Path(sys.argv[1])
payload = {
    "event": "observe_heartbeat",
    "type": "progress",
    "elapsed_seconds": int(sys.argv[3]),
    "child_pid": int(sys.argv[2]),
    "stdout_temp_path": str(stdout_path),
    "temp_stdout_bytes": stdout_path.stat().st_size if stdout_path.exists() else 0,
    "storage_dir": os.environ["AI_SCREENER_STORAGE_DIR"],
    "artifacts_dir": os.environ["AI_SCREENER_ARTIFACTS_DIR"],
    "market_limit": env_int("AI_SCREENER_MARKET_LIMIT"),
    "discovery_limit": env_int("AI_SCREENER_DISCOVERY_LIMIT"),
    "book_probe_limit": env_int("AI_SCREENER_BOOK_PROBE_LIMIT"),
    "book_probe_chunk_size": env_int("AI_SCREENER_BOOK_PROBE_CHUNK_SIZE"),
    "book_probe_chunk_sleep_seconds": float(os.environ["AI_SCREENER_BOOK_PROBE_CHUNK_SLEEP_SECONDS"]),
    "execution_mode": os.environ["AI_SCREENER_EXECUTION_MODE"],
    "executor_dry_run": env_bool("AI_SCREENER_EXECUTOR_DRY_RUN"),
    "enable_live": env_bool("AI_SCREENER_LIVE_ENABLED"),
    "kill_switch": env_bool("AI_SCREENER_KILL_SWITCH"),
    "executor_force_block": env_bool("AI_SCREENER_EXECUTOR_FORCE_BLOCK"),
    "heartbeat_interval_seconds": env_int("AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS"),
}
print(json.dumps(payload, sort_keys=True))
PY
}

monotonic_seconds() {
  # Wall-clock corrections must not make progress jump backwards.
  "$AI_SCREENER_PYTHON_BIN" -c 'import time; print(int(time.monotonic()))'
}

heartbeat_loop() {
  local stdout_path="$1"
  local child_pid="$2"
  local interval_seconds="$AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS"
  local started now
  local sleep_pid=""
  started="$(monotonic_seconds)"

  trap '[[ -n "$sleep_pid" ]] && kill "$sleep_pid" 2>/dev/null || true; exit 0' INT TERM
  while true; do
    sleep "$interval_seconds" &
    sleep_pid=$!
    wait "$sleep_pid" 2>/dev/null || return 0
    sleep_pid=""
    if ! kill -0 "$child_pid" 2>/dev/null; then
      return 0
    fi
    now="$(monotonic_seconds)"
    emit_heartbeat "$stdout_path" "$child_pid" "$((now - started))"
  done
}

stop_heartbeat_loop() {
  local heartbeat_pid="$1"
  if [[ -n "$heartbeat_pid" ]]; then
    if command -v pgrep >/dev/null 2>&1; then
      local heartbeat_child
      for heartbeat_child in $(pgrep -P "$heartbeat_pid" 2>/dev/null || true); do
        kill "$heartbeat_child" 2>/dev/null || true
      done
    fi
    kill "$heartbeat_pid" 2>/dev/null || true
    wait "$heartbeat_pid" 2>/dev/null || true
  fi
}

wait_for_process_group_exit() {
  local pgid="$1"
  local attempts="${2:-20}"
  local delay="${3:-0.1}"
  local i=0
  while [[ "$i" -lt "$attempts" ]]; do
    if ! kill -0 -- "-$pgid" 2>/dev/null; then
      return 0
    fi
    sleep "$delay"
    i=$((i + 1))
  done
  return 1
}

kill_observe_process_group() {
  local pgid="$1"
  if [[ -z "$pgid" ]]; then
    return 0
  fi
  if kill -0 -- "-$pgid" 2>/dev/null; then
    kill -- "-$pgid" 2>/dev/null || true
    if ! wait_for_process_group_exit "$pgid" 20 0.1; then
      kill -KILL -- "-$pgid" 2>/dev/null || true
      wait_for_process_group_exit "$pgid" 50 0.1 || true
    fi
  fi
}

wait_for_cycle() {
  local child_pid="$1"
  local heartbeat_pid="$2"
  local wait_status=0
  set +e
  wait "$child_pid"
  wait_status=$?
  set -e
  stop_heartbeat_loop "$heartbeat_pid"
  return "$wait_status"
}

cleanup_run_children() {
  if [[ -n "${heartbeat_pid:-}" ]]; then
    stop_heartbeat_loop "$heartbeat_pid"
  fi
  if [[ -n "${child_pgid:-}" ]]; then
    kill_observe_process_group "$child_pgid"
  elif [[ -n "${child_pid:-}" ]]; then
    kill_observe_process_group "$child_pid"
  fi
  if [[ -n "${child_pid:-}" ]]; then
    local wait_status=0
    set +e
    wait "$child_pid"
    wait_status=$?
    set -e
    return "$wait_status"
  fi
}

handle_run_signal() {
  local signal_status="${1:-143}"
  cleanup_run_children || true
  release_observe_lock
  exit "$signal_status"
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

case "$MODE" in
  run|--run|"")
    force_observe_only_env
    mkdir -p "$AI_SCREENER_STORAGE_DIR" "$AI_SCREENER_ARTIFACTS_DIR"
    acquire_observe_lock
    trap 'release_observe_lock' EXIT
    preflight >&2
    cycle_stdout="$(mktemp "${AI_SCREENER_STORAGE_DIR}/observe-cycle-stdout.XXXXXX.json")"
    setsid env PYTHONPATH="$ROOT_DIR${PYTHONPATH:+:$PYTHONPATH}" "$AI_SCREENER_PYTHON_BIN" -m src.run_cycle \
      --storage-dir "$AI_SCREENER_STORAGE_DIR" \
      --artifacts-dir "$AI_SCREENER_ARTIFACTS_DIR" \
      --market-limit "$AI_SCREENER_MARKET_LIMIT" \
      --discovery-limit "$AI_SCREENER_DISCOVERY_LIMIT" \
      --book-probe-limit "$AI_SCREENER_BOOK_PROBE_LIMIT" \
      --book-probe-chunk-size "$AI_SCREENER_BOOK_PROBE_CHUNK_SIZE" \
      --book-probe-chunk-sleep-seconds "$AI_SCREENER_BOOK_PROBE_CHUNK_SLEEP_SECONDS" \
      --execution-mode paper >"$cycle_stdout" &
    child_pid=$!
    child_pgid="$child_pid"
    heartbeat_loop "$cycle_stdout" "$child_pid" &
    heartbeat_pid=$!
    trap 'handle_run_signal 130' INT
    trap 'handle_run_signal 143' TERM
    if wait_for_cycle "$child_pid" "$heartbeat_pid"; then
      trap - INT TERM
      summarize_cycle_output "$cycle_stdout"
      rm -f "$cycle_stdout"
      release_observe_lock
      trap - EXIT
    else
      status=$?
      trap - INT TERM
      echo "[observe] run_cycle failed with exit status $status; stdout preserved at $cycle_stdout" >&2
      release_observe_lock
      trap - EXIT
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
    [[ "$#" -eq 4 ]] || fail "--emit-heartbeat-once requires PATH CHILD_PID ELAPSED_SECONDS"
    force_observe_only_env
    require_positive_int_value CHILD_PID "$3"
    require_nonnegative_int_value ELAPSED_SECONDS "$4"
    emit_heartbeat "$2" "$3" "$4"
    ;;
  --help|-h)
    echo "Usage: $0 [--run|--print-effective-env|--preflight-only|--summarize-cycle-output PATH|--emit-heartbeat-once PATH CHILD_PID ELAPSED_SECONDS]"
    ;;
  *)
    fail "unknown mode: $MODE"
    ;;
esac
