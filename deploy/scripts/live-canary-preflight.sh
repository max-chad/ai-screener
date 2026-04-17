#!/usr/bin/env bash
set -euo pipefail

MODE="${AI_SCREENER_EXECUTION_MODE:-live_canary}"
DRY_RUN="${AI_SCREENER_EXECUTOR_DRY_RUN:-true}"
LIVE_ENABLED="${AI_SCREENER_LIVE_ENABLED:-false}"
KILL_SWITCH="${AI_SCREENER_KILL_SWITCH:-true}"
ALLOWED_MARKETS="${AI_SCREENER_ALLOWED_MARKETS:-}"
DYNAMIC_ALLOWLIST_SIZE="${AI_SCREENER_DYNAMIC_ALLOWLIST_SIZE:-0}"

fail() {
  echo "[preflight] ERROR: $1" >&2
  exit 1
}

info() {
  echo "[preflight] $1"
}

command -v python >/dev/null 2>&1 || fail "python not found in PATH"

if [[ "$MODE" != "live_canary" ]]; then
  fail "AI_SCREENER_EXECUTION_MODE must be live_canary (current: $MODE)"
fi

if [[ "$LIVE_ENABLED" != "true" ]]; then
  fail "AI_SCREENER_LIVE_ENABLED must be true for canary runtime"
fi

if [[ "$KILL_SWITCH" != "false" ]]; then
  fail "AI_SCREENER_KILL_SWITCH must be false for canary runtime"
fi

if [[ -z "${ALLOWED_MARKETS// }" ]]; then
  if ! [[ "$DYNAMIC_ALLOWLIST_SIZE" =~ ^[0-9]+$ ]] || [[ "$DYNAMIC_ALLOWLIST_SIZE" -le 0 ]]; then
    fail "configure either AI_SCREENER_ALLOWED_MARKETS or AI_SCREENER_DYNAMIC_ALLOWLIST_SIZE>0"
  fi
  info "static allowlist empty: dynamic allowlist enabled (size=$DYNAMIC_ALLOWLIST_SIZE)"
fi

if [[ "$DRY_RUN" != "true" && "$DRY_RUN" != "false" ]]; then
  fail "AI_SCREENER_EXECUTOR_DRY_RUN must be true|false"
fi

if [[ "$DRY_RUN" == "false" ]]; then
  [[ -n "${POLYMARKET_API_KEY:-}" ]] || fail "POLYMARKET_API_KEY is required when AI_SCREENER_EXECUTOR_DRY_RUN=false"
  [[ -n "${POLYMARKET_PRIVATE_KEY:-}" ]] || fail "POLYMARKET_PRIVATE_KEY is required when AI_SCREENER_EXECUTOR_DRY_RUN=false"
  info "real submit mode requested (dry_run=false): credentials present"
else
  info "dry-run mode: real order submit disabled"
fi

python - <<'PY'
import importlib
modules = [
    'src.run_cycle',
    'src.live.polymarket_executor',
    'src.live.polymarket_submitter',
    'src.signals.scanner',
]
for name in modules:
    importlib.import_module(name)
print('[preflight] python module import check: OK')
PY

if command -v curl >/dev/null 2>&1; then
  if [[ "${AI_SCREENER_SKIP_NETWORK_CHECK:-false}" == "true" ]]; then
    info "network check skipped (AI_SCREENER_SKIP_NETWORK_CHECK=true)"
  else
    gamma_code="$(curl -sS -o /dev/null -w "%{http_code}" "https://gamma-api.polymarket.com/markets?limit=1&active=true&closed=false" || true)"
    if [[ "$gamma_code" != "200" ]]; then
      fail "gamma-api.polymarket.com returned HTTP ${gamma_code:-unknown}; run canary from a host with allowed egress/region"
    fi
    info "network check: gamma api reachable (HTTP 200)"
  fi
else
  info "curl not found: skipping network check"
fi

if command -v systemctl >/dev/null 2>&1; then
  info "systemctl detected: $(systemctl --version | head -n 1)"
else
  info "systemctl not found (ok for local smoke / container)"
fi

info "preflight passed"
