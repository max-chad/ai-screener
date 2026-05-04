#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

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
    fail "python not found in PATH"
  fi
fi
export AI_SCREENER_PYTHON_BIN="$PYTHON_BIN"

info "python runtime: $PYTHON_BIN"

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

TARGET_RUNTIME_RAW="${AI_SCREENER_POLYMARKET_ENABLE_TARGET_ADAPTER_RUNTIME:-false}"
TARGET_RUNTIME_NORMALIZED="$(printf '%s' "$TARGET_RUNTIME_RAW" | tr '[:upper:]' '[:lower:]')"
TARGET_RUNTIME_ENABLED=false
case "$TARGET_RUNTIME_NORMALIZED" in
  true|1|yes|y|on) TARGET_RUNTIME_ENABLED=true ;;
esac
if [[ "$DRY_RUN" == "false" && "$TARGET_RUNTIME_ENABLED" != "true" ]]; then
  fail "AI_SCREENER_POLYMARKET_ENABLE_TARGET_ADAPTER_RUNTIME=true is required when dry_run=false"
fi

"$PYTHON_BIN" - <<'PY'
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
  [[ -n "${POLYMARKET_L1_PRIVATE_KEY:-${POLYMARKET_TRADER_PRIVATE_KEY:-}}" ]] || fail "POLYMARKET_L1_PRIVATE_KEY (or POLYMARKET_TRADER_PRIVATE_KEY) is required when AI_SCREENER_EXECUTOR_DRY_RUN=false"
  [[ -n "${POLY_ADDRESS:-${POLYMARKET_ADDRESS:-}}" ]] || fail "POLY_ADDRESS (or POLYMARKET_ADDRESS) is required when AI_SCREENER_EXECUTOR_DRY_RUN=false"
  "$PYTHON_BIN" - <<'PY'
import os

try:
    from py_clob_client.signer import Signer
except Exception as exc:
    raise SystemExit(f"[preflight] ERROR: py_clob_client dependency missing: {exc}")

chain_id_raw = os.getenv("POLYMARKET_CHAIN_ID", "137")
try:
    chain_id = int(chain_id_raw)
except ValueError:
    raise SystemExit(f"[preflight] ERROR: POLYMARKET_CHAIN_ID must be integer (got {chain_id_raw!r})")
if chain_id <= 0:
    raise SystemExit(f"[preflight] ERROR: POLYMARKET_CHAIN_ID must be > 0 (got {chain_id})")

l1_key = (os.getenv("POLYMARKET_L1_PRIVATE_KEY") or os.getenv("POLYMARKET_TRADER_PRIVATE_KEY") or "").strip()
if l1_key and not l1_key.startswith("0x"):
    l1_key = f"0x{l1_key}"
signer_address = (os.getenv("POLY_ADDRESS") or os.getenv("POLYMARKET_ADDRESS") or "").strip().lower()

if not l1_key:
    raise SystemExit("[preflight] ERROR: missing L1 private key")
if not signer_address:
    raise SystemExit("[preflight] ERROR: missing signer POLY_ADDRESS")

derived = Signer(l1_key, chain_id).address().strip().lower()
if derived != signer_address:
    raise SystemExit(
        "[preflight] ERROR: POLY_ADDRESS does not match POLYMARKET_L1_PRIVATE_KEY "
        f"(derived={derived}, configured={signer_address})"
    )

funder_env = (os.getenv("POLY_FUNDER_ADDRESS") or os.getenv("POLYMARKET_FUNDER_ADDRESS") or "").strip().lower()
funder = funder_env or signer_address
signature_type_raw = (os.getenv("POLYMARKET_SIGNATURE_TYPE") or "").strip()
if signature_type_raw:
    try:
        signature_type = int(signature_type_raw)
    except ValueError:
        raise SystemExit(f"[preflight] ERROR: POLYMARKET_SIGNATURE_TYPE must be integer (got {signature_type_raw!r})")
else:
    signature_type = 2 if funder and funder != signer_address else 0

if signature_type in {1, 2}:
    if not funder_env:
        raise SystemExit(
            "[preflight] ERROR: POLYMARKET_FUNDER_ADDRESS (or POLY_FUNDER_ADDRESS) is required when "
            "POLYMARKET_SIGNATURE_TYPE is 1 or 2"
        )
    if funder == signer_address:
        raise SystemExit(
            "[preflight] ERROR: proxy/safe signature type requires funder address distinct from signer POLY_ADDRESS"
        )

print(
    "[preflight] live signer config: "
    f"chain_id={chain_id}, signature_type={signature_type}, "
    f"funder={'set' if bool(funder_env) else 'missing'}"
)
PY
  info "real submit mode requested (dry_run=false): credentials + signer config present"
else
  info "dry-run mode: real order submit disabled"
fi

"$PYTHON_BIN" - <<'PY'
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

"$PYTHON_BIN" - <<'PY'
import json
import os
from pathlib import Path

from src.live.polymarket_capability_probe import probe_polymarket_capabilities


def _parse_bool(raw: str | None, default: bool = False) -> bool:
    if raw is None or not str(raw).strip():
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "y", "on"}


target_runtime_enabled = _parse_bool(os.getenv("AI_SCREENER_POLYMARKET_ENABLE_TARGET_ADAPTER_RUNTIME"), False)
report = probe_polymarket_capabilities(
    Path.cwd(),
    target_adapter_runtime_enabled=target_runtime_enabled,
)
readiness = report.readiness
blockers = ",".join(readiness.blockers) if readiness.blockers else "none"
print(
    "[preflight] capability probe: "
    f"mode={report.mode} stage={readiness.stage} "
    f"target_adapter_runtime_enabled={readiness.target_adapter_runtime_enabled} "
    f"operationally_ready={readiness.operationally_ready} blockers={blockers}"
)
artifact_dir_raw = os.getenv("AI_SCREENER_PREFLIGHT_ARTIFACTS_DIR", "").strip()
if artifact_dir_raw:
    artifact_dir = Path(artifact_dir_raw)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    preflight_id = os.getenv("AI_SCREENER_PREFLIGHT_ID", "latest").strip() or "latest"
    safe_preflight_id = "".join(
        character if character.isalnum() or character in {"-", "_", "."} else "_"
        for character in preflight_id
    )
    artifact_path = artifact_dir / f"preflight-{safe_preflight_id}.json"
    artifact_payload = {
        "schema_version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "mode": report.mode,
        "stage": readiness.stage,
        "target_adapter_runtime_enabled": bool(readiness.target_adapter_runtime_enabled),
        "operationally_ready": bool(readiness.operationally_ready),
        "blockers": list(readiness.blockers),
    }
    artifact_path.write_text(json.dumps(artifact_payload, sort_keys=True) + "\n", encoding="utf-8")
    print(f"[preflight] capability probe artifact: {artifact_path}")
if not target_runtime_enabled:
    if not _parse_bool(os.getenv("AI_SCREENER_EXECUTOR_DRY_RUN"), True):
        raise SystemExit(
            "[preflight] ERROR: AI_SCREENER_POLYMARKET_ENABLE_TARGET_ADAPTER_RUNTIME=true is required when dry_run=false"
        )
elif not readiness.operationally_ready:
    raise SystemExit(f"[preflight] ERROR: target runtime capability probe blocked: {blockers}")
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
