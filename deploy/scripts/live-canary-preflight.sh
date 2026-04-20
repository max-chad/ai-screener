#!/usr/bin/env bash
set -euo pipefail

MODE="${AI_SCREENER_EXECUTION_MODE:-live_canary}"
DRY_RUN="${AI_SCREENER_EXECUTOR_DRY_RUN:-true}"
LIVE_ENABLED="${AI_SCREENER_LIVE_ENABLED:-false}"
KILL_SWITCH="${AI_SCREENER_KILL_SWITCH:-true}"
ALLOWED_MARKETS="${AI_SCREENER_ALLOWED_MARKETS:-}"
DYNAMIC_ALLOWLIST_SIZE="${AI_SCREENER_DYNAMIC_ALLOWLIST_SIZE:-0}"
AUTO_ALLOWLIST_SIZE="${AI_SCREENER_AUTO_ALLOWLIST_SIZE:-0}"
MAX_ORDER_NOTIONAL="${AI_SCREENER_MAX_ORDER_NOTIONAL:-2}"
MAX_LIVE_SUBMITS_PER_CYCLE="${AI_SCREENER_EXECUTOR_MAX_LIVE_SUBMITS_PER_CYCLE:-3}"
MAX_LIVE_NOTIONAL_PER_CYCLE="${AI_SCREENER_EXECUTOR_MAX_LIVE_NOTIONAL_PER_CYCLE:-5}"
CAPITAL_USD="${AI_SCREENER_CAPITAL_USD:-}"
MAX_ORDER_FRACTION="${AI_SCREENER_MAX_ORDER_FRACTION:-0.02}"
MAX_CYCLE_FRACTION="${AI_SCREENER_MAX_CYCLE_FRACTION:-0.10}"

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
  DYNAMIC_OK=false
  AUTO_OK=false
  if [[ "$DYNAMIC_ALLOWLIST_SIZE" =~ ^[0-9]+$ ]] && [[ "$DYNAMIC_ALLOWLIST_SIZE" -gt 0 ]]; then
    DYNAMIC_OK=true
  fi
  if [[ "$AUTO_ALLOWLIST_SIZE" =~ ^[0-9]+$ ]] && [[ "$AUTO_ALLOWLIST_SIZE" -gt 0 ]]; then
    AUTO_OK=true
  fi
  if [[ "$DYNAMIC_OK" != "true" && "$AUTO_OK" != "true" ]]; then
    fail "configure AI_SCREENER_ALLOWED_MARKETS or enable AI_SCREENER_DYNAMIC_ALLOWLIST_SIZE>0 / AI_SCREENER_AUTO_ALLOWLIST_SIZE>0"
  fi
  info "static allowlist empty: dynamic/auto allowlist enabled (dynamic=$DYNAMIC_ALLOWLIST_SIZE auto=$AUTO_ALLOWLIST_SIZE)"
fi

if [[ "$DRY_RUN" != "true" && "$DRY_RUN" != "false" ]]; then
  fail "AI_SCREENER_EXECUTOR_DRY_RUN must be true|false"
fi

python - <<'PY'
import os


def _parse_float(name: str, default: float | None = None, *, positive: bool = False) -> float:
    raw = os.getenv(name)
    if raw is None:
        if default is None:
            raise SystemExit(f"[preflight] ERROR: missing env {name}")
        value = default
    else:
        try:
            value = float(raw)
        except ValueError:
            raise SystemExit(f"[preflight] ERROR: {name} must be numeric (got: {raw!r})")
    if positive and value <= 0.0:
        raise SystemExit(f"[preflight] ERROR: {name} must be > 0 (got: {value})")
    if value != value or value in (float('inf'), float('-inf')):
        raise SystemExit(f"[preflight] ERROR: {name} must be finite")
    return value


def _parse_int(name: str, default: int | None = None, *, positive: bool = False) -> int:
    raw = os.getenv(name)
    if raw is None:
        if default is None:
            raise SystemExit(f"[preflight] ERROR: missing env {name}")
        value = default
    else:
        try:
            value = int(raw)
        except ValueError:
            raise SystemExit(f"[preflight] ERROR: {name} must be integer (got: {raw!r})")
    if positive and value <= 0:
        raise SystemExit(f"[preflight] ERROR: {name} must be > 0 (got: {value})")
    return value

max_order_notional = _parse_float("AI_SCREENER_MAX_ORDER_NOTIONAL", 2.0, positive=True)
max_live_submits = _parse_int("AI_SCREENER_EXECUTOR_MAX_LIVE_SUBMITS_PER_CYCLE", 3, positive=True)
max_live_notional = _parse_float("AI_SCREENER_EXECUTOR_MAX_LIVE_NOTIONAL_PER_CYCLE", 5.0, positive=True)

if max_order_notional > max_live_notional:
    raise SystemExit(
        "[preflight] ERROR: AI_SCREENER_MAX_ORDER_NOTIONAL cannot exceed AI_SCREENER_EXECUTOR_MAX_LIVE_NOTIONAL_PER_CYCLE"
    )

capital_raw = os.getenv("AI_SCREENER_CAPITAL_USD", "").strip()
if capital_raw:
    capital = _parse_float("AI_SCREENER_CAPITAL_USD", positive=True)
    max_order_fraction = _parse_float("AI_SCREENER_MAX_ORDER_FRACTION", 0.02, positive=True)
    max_cycle_fraction = _parse_float("AI_SCREENER_MAX_CYCLE_FRACTION", 0.10, positive=True)
    if max_order_fraction > 1.0 or max_cycle_fraction > 1.0:
        raise SystemExit("[preflight] ERROR: AI_SCREENER_MAX_ORDER_FRACTION and AI_SCREENER_MAX_CYCLE_FRACTION must be <= 1")

    allowed_order_notional = capital * max_order_fraction
    allowed_cycle_notional = capital * max_cycle_fraction
    if max_order_notional > allowed_order_notional + 1e-9:
        raise SystemExit(
            "[preflight] ERROR: AI_SCREENER_MAX_ORDER_NOTIONAL exceeds configured capital fraction "
            f"({max_order_notional} > {allowed_order_notional:.6f})"
        )
    if max_live_notional > allowed_cycle_notional + 1e-9:
        raise SystemExit(
            "[preflight] ERROR: AI_SCREENER_EXECUTOR_MAX_LIVE_NOTIONAL_PER_CYCLE exceeds configured capital fraction "
            f"({max_live_notional} > {allowed_cycle_notional:.6f})"
        )

print(
    "[preflight] runtime risk caps: "
    f"max_order_notional={max_order_notional}, "
    f"max_live_submits_per_cycle={max_live_submits}, "
    f"max_live_notional_per_cycle={max_live_notional}"
)
if capital_raw:
    print(
        "[preflight] capital profile: "
        f"capital={capital_raw}, max_order_fraction={os.getenv('AI_SCREENER_MAX_ORDER_FRACTION','0.02')}, "
        f"max_cycle_fraction={os.getenv('AI_SCREENER_MAX_CYCLE_FRACTION','0.10')}"
    )
PY

if [[ "$DRY_RUN" == "false" ]]; then
  [[ -n "${POLYMARKET_API_KEY:-}" ]] || fail "POLYMARKET_API_KEY is required when AI_SCREENER_EXECUTOR_DRY_RUN=false"
  [[ -n "${POLYMARKET_PRIVATE_KEY:-}" ]] || fail "POLYMARKET_PRIVATE_KEY is required when AI_SCREENER_EXECUTOR_DRY_RUN=false"
  [[ -n "${POLYMARKET_PASSPHRASE:-}" ]] || fail "POLYMARKET_PASSPHRASE is required when AI_SCREENER_EXECUTOR_DRY_RUN=false"
  [[ -n "${POLY_ADDRESS:-${POLYMARKET_ADDRESS:-}}" ]] || fail "POLY_ADDRESS (or POLYMARKET_ADDRESS) is required when AI_SCREENER_EXECUTOR_DRY_RUN=false"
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
