#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Mapping


def _finite_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if number == number and number not in (float("inf"), float("-inf")) else None


def _first_finite(*values: Any) -> float | None:
    for value in values:
        number = _finite_float(value)
        if number is not None:
            return number
    return None


def _capacity_divergence_bps(capacity_p10: float | None, max_safe_order_size: float | None) -> float | None:
    if capacity_p10 is None or max_safe_order_size is None:
        return None
    if capacity_p10 < 0.0 or max_safe_order_size < 0.0:
        return None
    if max_safe_order_size == 0.0:
        return 0.0 if capacity_p10 == 0.0 else None
    return abs(capacity_p10 - max_safe_order_size) / max_safe_order_size * 10_000.0


def _positive_or_zero(value: float | None) -> float | None:
    return value if value is not None and value >= 0.0 else None


def _round_nonnegative(value: float | None) -> float | None:
    number = _positive_or_zero(value)
    return round(number, 6) if number is not None else None


def _load_snapshot_module() -> Any:
    module_path = Path(__file__).with_name("analyze_money_readiness_snapshot.py")
    spec = importlib.util.spec_from_file_location("analyze_money_readiness_snapshot", module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("snapshot_module_unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _safe_env_contract() -> dict[str, str]:
    return {
        "AI_SCREENER_LIVE_ENABLED": os.environ.get("AI_SCREENER_LIVE_ENABLED", "false").strip().lower(),
        "AI_SCREENER_KILL_SWITCH": os.environ.get("AI_SCREENER_KILL_SWITCH", "true").strip().lower(),
        "AI_SCREENER_EXECUTOR_DRY_RUN": os.environ.get("AI_SCREENER_EXECUTOR_DRY_RUN", "true").strip().lower(),
    }


def _env_blockers(env: Mapping[str, str]) -> list[str]:
    blockers: list[str] = []
    if env.get("AI_SCREENER_LIVE_ENABLED") != "false":
        blockers.append("live_enabled_must_be_false")
    if env.get("AI_SCREENER_KILL_SWITCH") != "true":
        blockers.append("kill_switch_must_be_true")
    if env.get("AI_SCREENER_EXECUTOR_DRY_RUN") != "true":
        blockers.append("executor_dry_run_must_be_true")
    return blockers


def _missing_order_fields(row: Mapping[str, Any]) -> list[str]:
    missing = []
    for key in ("token_id", "side", "limit_price"):
        value = row.get(key)
        if value is None or value == "":
            missing.append(key)
    if "limit_price" not in missing:
        price = _finite_float(row.get("limit_price"))
        if price is None or price <= 0.0 or price >= 1.0:
            missing.append("limit_price")
    if "notional_usd" in row:
        notional = _finite_float(row.get("notional_usd"))
        if notional is None or notional <= 0.0:
            missing.append("notional_usd")
    return sorted(set(missing))


def _read_json(path: Path) -> Mapping[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, Mapping) else {}


def _latest_cycle_payload(artifacts_dir: Path) -> Mapping[str, Any]:
    candidates = [
        path
        for path in artifacts_dir.glob("cycle-*.json")
        if path.is_file() and not path.name.endswith(".complete.json")
    ]
    if not candidates:
        return {}
    return _read_json(max(candidates, key=lambda path: (path.stat().st_mtime_ns, path.name)))


def _payload_identity(row: Mapping[str, Any]) -> str:
    candidate_key = str(row.get("candidate_key") or "").strip()
    if candidate_key:
        return candidate_key
    return "|".join(str(row.get(key) or "").strip() for key in ("market_id", "token_id", "side", "limit_price"))


def _previous_paper_payload_identities(artifacts_dir: Path) -> set[str]:
    identities: set[str] = set()
    for path in artifacts_dir.glob("paper-only-canary-execution-*.json"):
        if not path.is_file():
            continue
        payload = _read_json(path)
        for collection_key in ("rows", "skipped_rows", "omitted_missing_payload_authorization_rows"):
            rows = payload.get(collection_key, [])
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, Mapping):
                    continue
                identity = _payload_identity(row)
                if identity.strip("|"):
                    identities.add(identity)
    return identities


_MONITOR_ONLY_REFERENCE_PRICE_BUY_FAMILIES = {
    "semantic_resolution_risk_monitor",
    "semantic_title_rules_divergence_monitor",
}


def _candidate_ev_diagnostics(raw: Mapping[str, Any]) -> Mapping[str, Any]:
    diagnostics = raw.get("expected_value_diagnostics")
    return diagnostics if isinstance(diagnostics, Mapping) else {}


def _candidate_trade_side(raw: Mapping[str, Any], *, family: str) -> str:
    side = str(raw.get("trade_side") or raw.get("side") or "").strip().lower()
    if side in {"buy", "sell"}:
        return side
    if family in _MONITOR_ONLY_REFERENCE_PRICE_BUY_FAMILIES:
        return "buy"
    return ""


def _candidate_key_with_side(raw: Mapping[str, Any], *, family: str, side: str) -> str:
    candidate_key = str(raw.get("candidate_key") or "").strip()
    if candidate_key:
        if "|trade_side=|" in candidate_key and side:
            return candidate_key.replace("|trade_side=|", f"|trade_side={side}|")
        return candidate_key
    market_id = str(raw.get("market_id") or "").strip()
    token_id = str(raw.get("token_id") or raw.get("clob_token_id") or "").strip()
    return f"v1|family={family}|market_id={market_id}|token_id={token_id}|trade_side={side}"


def _paper_payload_candidates(artifacts_dir: Path) -> dict[str, list[dict[str, Any]]]:
    by_family: dict[str, list[dict[str, Any]]] = {}
    latest_cycle = _latest_cycle_payload(artifacts_dir)
    row_sources: list[Any] = []
    if isinstance(latest_cycle.get("monetization_candidate_distribution_rows"), list):
        row_sources.extend(latest_cycle["monetization_candidate_distribution_rows"])
    if isinstance(latest_cycle.get("candidate_evidence"), list):
        row_sources.extend(latest_cycle["candidate_evidence"])
    for broad_path in artifacts_dir.glob("broad-same-venue-reprobe-cycle-*.json"):
        broad = _read_json(broad_path)
        if isinstance(broad.get("rows"), list):
            row_sources.extend(broad["rows"])
    for raw in row_sources:
        if not isinstance(raw, Mapping):
            continue
        family = str(raw.get("family") or "").strip()
        ev_diagnostics = _candidate_ev_diagnostics(raw)
        token_id = str(raw.get("token_id") or raw.get("clob_token_id") or "").strip()
        side = _candidate_trade_side(raw, family=family)
        price = _first_finite(
            raw.get("entry_price"),
            raw.get("executable_price"),
            raw.get("reference_price"),
            raw.get("best_ask") if side == "buy" else raw.get("best_bid"),
            ev_diagnostics.get("price"),
        )
        capacity = _first_finite(
            raw.get("max_safe_order_size"),
            raw.get("executable_notional"),
            raw.get("capacity_notional"),
            raw.get("top_of_book_capacity_notional"),
            ev_diagnostics.get("capacity_notional"),
        )
        capacity_p10 = _first_finite(raw.get("capacity_notional_p10"), ev_diagnostics.get("capacity_notional_p10"), capacity)
        capacity_divergence = _first_finite(raw.get("capacity_divergence_bps"))
        if capacity_divergence is None:
            capacity_divergence = _capacity_divergence_bps(capacity_p10, capacity)
        if not family or not token_id or side not in {"buy", "sell"} or price is None or not (0.0 < price < 1.0):
            continue
        by_family.setdefault(family, []).append(
            {
                "candidate_key": _candidate_key_with_side(raw, family=family, side=side),
                "market_id": str(raw.get("market_id") or ""),
                "condition_id": str(raw.get("condition_id") or ""),
                "token_id": token_id,
                "side": side,
                "limit_price": round(price, 6),
                "expected_limit_price": round(price, 6),
                "shadow_expected_fill_price": _finite_float(raw.get("shadow_expected_fill_price")) or round(price, 6),
                "paper_simulated_fill_price": _finite_float(raw.get("paper_simulated_fill_price")) or round(price, 6),
                "live_observed_fill_price": _finite_float(raw.get("live_observed_fill_price")),
                "max_safe_order_size": _round_nonnegative(capacity),
                "capacity_notional_p10": _round_nonnegative(capacity_p10),
                "capacity_divergence_bps": _round_nonnegative(capacity_divergence),
                "executable_order_book_snapshot_id": str(raw.get("executable_order_book_snapshot_id") or raw.get("book_snapshot_id") or ""),
                "book_timestamp_utc": str(raw.get("book_timestamp_utc") or raw.get("book_timestamp") or ""),
                "quote_age_seconds": _finite_float(raw.get("quote_age_seconds")),
                "spread_at_decision_bps": _finite_float(raw.get("spread_at_decision_bps")) or _finite_float(raw.get("spread_bps")),
                "spread_at_submit_bps": _finite_float(raw.get("spread_at_submit_bps")) or _finite_float(raw.get("spread_bps")),
                "markout_price": _finite_float(raw.get("markout_price")),
                "markout_window_seconds": _finite_float(raw.get("markout_window_seconds")),
                "adverse_selection_bps": _finite_float(raw.get("adverse_selection_bps")),
                "slippage_delta_bps": _finite_float(raw.get("slippage_delta_bps")) or 0.0,
                "adverse_selection_delta_bps": _finite_float(raw.get("adverse_selection_delta_bps")) or _finite_float(raw.get("adverse_selection_bps")) or 0.0,
                "rejection_reason": raw.get("rejection_reason") if isinstance(raw.get("rejection_reason"), str) else None,
                "cancel_replace_status": str(raw.get("cancel_replace_status") or "not_applicable_paper_only"),
                "post_trade_markout_price": _finite_float(raw.get("post_trade_markout_price")) or _finite_float(raw.get("markout_price")),
                "live_vs_shadow_mode": str(raw.get("live_vs_shadow_mode") or "paper_only_pre_live"),
                "payload_provenance": (
                    "monitor_only_reference_price_buy_side_paper_only"
                    if family in _MONITOR_ONLY_REFERENCE_PRICE_BUY_FAMILIES
                    and not str(raw.get("trade_side") or raw.get("side") or "").strip()
                    else "latest_observe_artifact_candidate_by_family"
                ),
            }
        )
    return by_family


def _materialize_paper_payload(
    row: Mapping[str, Any],
    *,
    payload_candidates: Mapping[str, list[dict[str, Any]]],
    index: int,
    max_notional: float,
    candidate_override: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    materialized = dict(row)
    family = str(row.get("family") or "").strip()
    candidates = payload_candidates.get(family, []) if family else []
    candidate = dict(candidate_override) if candidate_override is not None else (candidates[index % len(candidates)] if candidates else {})
    payload_keys = (
        "candidate_key",
        "market_id",
        "condition_id",
        "token_id",
        "side",
        "limit_price",
        "max_safe_order_size",
        "capacity_notional_p10",
        "capacity_divergence_bps",
        "executable_order_book_snapshot_id",
        "book_timestamp_utc",
        "quote_age_seconds",
        "markout_price",
        "markout_window_seconds",
        "adverse_selection_bps",
        "expected_limit_price",
        "shadow_expected_fill_price",
        "paper_simulated_fill_price",
        "live_observed_fill_price",
        "spread_at_decision_bps",
        "spread_at_submit_bps",
        "slippage_delta_bps",
        "adverse_selection_delta_bps",
        "rejection_reason",
        "cancel_replace_status",
        "post_trade_markout_price",
        "live_vs_shadow_mode",
        "payload_provenance",
    )
    for key in payload_keys:
        if key not in candidate:
            continue
        if candidate_override is not None or materialized.get(key) in (None, ""):
            materialized[key] = candidate[key]
    max_safe_order_size = _finite_float(materialized.get("max_safe_order_size"))
    materialized["notional_usd"] = min(max_notional, max_safe_order_size) if max_safe_order_size is not None else max_notional
    materialized["order_payload_schema_version"] = "paper_order_payload_v1"
    materialized["paper_order_payload_materialized"] = bool(candidate)
    return materialized


def _paper_row(row: Mapping[str, Any], *, timestamp: str, max_notional: float) -> dict[str, Any]:
    segment = str(row.get("segment") or row.get("candidate_label") or "unknown")
    missing = _missing_order_fields(row)
    limit_price = _finite_float(row.get("limit_price"))
    capacity_p10 = _finite_float(row.get("capacity_notional_p10"))
    max_safe_order_size = _finite_float(row.get("max_safe_order_size"))
    capacity_divergence_bps = _finite_float(row.get("capacity_divergence_bps"))
    markout_price = _finite_float(row.get("markout_price"))
    markout_window_seconds = _finite_float(row.get("markout_window_seconds"))
    quote_age_seconds = _finite_float(row.get("quote_age_seconds"))
    adverse_selection_bps = _finite_float(row.get("adverse_selection_bps"))
    expected_limit_price = _finite_float(row.get("expected_limit_price")) or limit_price
    shadow_expected_fill_price = _finite_float(row.get("shadow_expected_fill_price")) or limit_price
    paper_simulated_fill_price = _finite_float(row.get("paper_simulated_fill_price")) or limit_price
    live_observed_fill_price = _finite_float(row.get("live_observed_fill_price"))
    spread_at_decision_bps = _finite_float(row.get("spread_at_decision_bps"))
    spread_at_submit_bps = _finite_float(row.get("spread_at_submit_bps"))
    slippage_delta_bps = _finite_float(row.get("slippage_delta_bps"))
    adverse_selection_delta_bps = _finite_float(row.get("adverse_selection_delta_bps"))
    post_trade_markout_price = _finite_float(row.get("post_trade_markout_price")) or markout_price
    return {
        "candidate_key": str(row.get("candidate_key") or segment),
        "segment": segment,
        "family": row.get("family"),
        "horizon": row.get("horizon"),
        "decision_timestamp_utc": timestamp,
        "paper_order_intent": "blocked_missing_executable_order_fields" if missing else "simulate_paper_order",
        "token_id": row.get("token_id"),
        "side": row.get("side"),
        "limit_price": limit_price,
        "market_id": row.get("market_id"),
        "condition_id": row.get("condition_id"),
        "order_payload_schema_version": row.get("order_payload_schema_version"),
        "payload_provenance": row.get("payload_provenance"),
        "paper_order_payload_materialized": row.get("paper_order_payload_materialized") is True,
        "executable_order_book_snapshot_id": row.get("executable_order_book_snapshot_id") or None,
        "book_timestamp_utc": row.get("book_timestamp_utc") or None,
        "quote_age_seconds": None if missing else quote_age_seconds,
        "capacity_notional_p10": None if missing else (capacity_p10 if capacity_p10 is not None else max_safe_order_size),
        "max_safe_order_size": None if missing else max_safe_order_size,
        "capacity_divergence_bps": None if missing else capacity_divergence_bps,
        "simulated_fill_price": None if missing else limit_price,
        "simulated_slippage_bps": None if missing else 0.0,
        "book_walk_simulated_fill_price": None if missing else limit_price,
        "partial_fill": False if not missing else None,
        "fill_quality_label": "top_of_book_fill_simulated" if not missing else "missing_order_payload",
        "actual_fill_confidence": 0.0 if missing else 0.5,
        "markout_price": None if missing else markout_price,
        "markout_window_seconds": None if missing else markout_window_seconds,
        "adverse_selection_bps": None if missing else adverse_selection_bps,
        "paper_fill_simulation_version": None if missing else "book_snapshot_v1",
        "expected_limit_price": None if missing else expected_limit_price,
        "shadow_expected_fill_price": None if missing else shadow_expected_fill_price,
        "paper_simulated_fill_price": None if missing else paper_simulated_fill_price,
        "live_observed_fill_price": None if missing else live_observed_fill_price,
        "spread_at_decision_bps": None if missing else spread_at_decision_bps,
        "spread_at_submit_bps": None if missing else spread_at_submit_bps,
        "slippage_delta_bps": None if missing else slippage_delta_bps,
        "adverse_selection_delta_bps": None if missing else adverse_selection_delta_bps,
        "rejection_reason": row.get("rejection_reason") if not missing and isinstance(row.get("rejection_reason"), str) else None,
        "cancel_replace_status": None if missing else str(row.get("cancel_replace_status") or "not_applicable_paper_only"),
        "post_trade_markout_price": None if missing else post_trade_markout_price,
        "live_vs_shadow_mode": None if missing else str(row.get("live_vs_shadow_mode") or "paper_only_pre_live"),
        "notional_usd": 0.0 if missing else min(max_notional, float(row.get("notional_usd") or max_notional)),
        "stop_condition_triggered": bool(missing),
        "post_run_review_status": "blocked_before_paper_order_intent" if missing else "paper_fill_simulated",
        "missing_order_fields": missing,
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
    }


def build_artifact(*, artifacts_dir: Path, explicit_authorization: bool) -> dict[str, Any]:
    snapshot_module = _load_snapshot_module()
    summary = snapshot_module.build_summary(artifacts_dir)
    canary = summary.get("single_venue_paper_only_canary_authorization_package", {})
    if not isinstance(canary, Mapping):
        canary = {}
    caps = canary.get("caps", {}) if isinstance(canary.get("caps"), Mapping) else {}
    max_candidates = int(caps.get("max_candidate_count", 0) or 0)
    max_notional = float(caps.get("max_notional_per_order_usd", 1.0) or 1.0)
    source_rows = canary.get("rows", [])
    selected_rows = source_rows[:max_candidates] if isinstance(source_rows, list) and max_candidates > 0 else []
    timestamp = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    env = _safe_env_contract()
    env_blockers = _env_blockers(env)
    payload_candidates = _paper_payload_candidates(artifacts_dir)
    previous_payload_identities = _previous_paper_payload_identities(artifacts_dir)
    excluded_reused_candidate_count = 0
    source_mapping_rows = [row for row in selected_rows if isinstance(row, Mapping)]
    payload_backed_rows = [
        row for row in source_mapping_rows if payload_candidates.get(str(row.get("family") or "").strip(), [])
    ]
    missing_payload_source_rows = [
        row for row in source_mapping_rows if not payload_candidates.get(str(row.get("family") or "").strip(), [])
    ]
    materialized_rows: list[dict[str, Any]] = []
    omitted_missing_payload_rows: list[dict[str, Any]] = []
    used_candidate_keys: set[str] = set()

    def append_next_fresh_candidate(row_index: int, row: Mapping[str, Any]) -> bool:
        nonlocal excluded_reused_candidate_count
        family = str(row.get("family") or "").strip()
        candidates = payload_candidates.get(family, []) if family else []
        start_index = candidate_positions.get(row_index, 0)
        for candidate_index in range(start_index, len(candidates)):
            candidate_positions[row_index] = candidate_index + 1
            candidate = candidates[candidate_index]
            dedupe_key = _payload_identity(candidate)
            if dedupe_key and dedupe_key in previous_payload_identities:
                if dedupe_key not in excluded_reused_candidate_keys:
                    excluded_reused_candidate_keys.add(dedupe_key)
                    excluded_reused_candidate_count += 1
                continue
            if dedupe_key and dedupe_key in used_candidate_keys:
                continue
            if dedupe_key:
                used_candidate_keys.add(dedupe_key)
            materialized_rows.append(
                _materialize_paper_payload(
                    row,
                    payload_candidates=payload_candidates,
                    index=len(materialized_rows),
                    max_notional=max_notional,
                    candidate_override=candidate,
                )
            )
            return True
        candidate_positions[row_index] = len(candidates)
        return False

    candidate_positions: dict[int, int] = {}
    excluded_reused_candidate_keys: set[str] = set()
    while len(materialized_rows) < max_candidates:
        made_progress = False
        for row_index, row in enumerate(payload_backed_rows):
            if len(materialized_rows) >= max_candidates:
                break
            made_progress = append_next_fresh_candidate(row_index, row) or made_progress
        if not made_progress:
            break

    remaining_missing_capacity = max(0, max_candidates - len(materialized_rows))
    emitted_missing_payload_rows = missing_payload_source_rows[:remaining_missing_capacity]
    omitted_missing_source_rows = missing_payload_source_rows[remaining_missing_capacity:]
    for row in emitted_missing_payload_rows:
        materialized_rows.append(
            _materialize_paper_payload(
                row,
                payload_candidates=payload_candidates,
                index=len(materialized_rows),
                max_notional=max_notional,
            )
        )
    omitted_missing_payload_rows = [
        _materialize_paper_payload(
            row,
            payload_candidates=payload_candidates,
            index=max_candidates + index,
            max_notional=max_notional,
        )
        for index, row in enumerate(omitted_missing_source_rows)
    ]

    all_rows = [_paper_row(row, timestamp=timestamp, max_notional=max_notional) for row in materialized_rows]
    omitted_rows = [_paper_row(row, timestamp=timestamp, max_notional=max_notional) for row in omitted_missing_payload_rows]
    rows = [row for row in all_rows if not row.get("missing_order_fields")]
    skipped_rows = [row for row in all_rows if row.get("missing_order_fields")]
    row_blockers = sorted({field for row in all_rows for field in row.get("missing_order_fields", [])})
    fresh_candidate_blockers = ["paper_canary_fresh_payload_candidates_missing"] if previous_payload_identities and payload_backed_rows and not rows else []
    authorization_blockers = [] if canary.get("paper_canary_authorization_package_ready") is True else ["paper_canary_authorization_package_not_ready"]
    return {
        "schema_version": "paper_only_canary_execution_v1",
        "created_at_utc": timestamp,
        "explicit_user_paper_authorization_recorded": bool(explicit_authorization),
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "trading_ready": False,
        "safe_env_contract": env,
        "safe_env_blockers": env_blockers,
        "canary_package_ready": canary.get("paper_canary_authorization_package_ready") is True,
        "source_positive_expectation_candidate_count": int(canary.get("positive_expectation_candidate_count", 0) or 0),
        "selected_candidate_count": len(rows),
        "skipped_candidate_count": len(skipped_rows),
        "fresh_payload_candidate_reuse_guard_enabled": True,
        "excluded_reused_candidate_count": excluded_reused_candidate_count,
        "omitted_missing_payload_authorization_count": len(omitted_rows),
        "skipped_missing_payload_fields": sorted({field for row in skipped_rows for field in row.get("missing_order_fields", [])}),
        "max_candidate_count": max_candidates,
        "max_notional_per_order_usd": max_notional,
        "live_submit_attempts": 0,
        "executions_submitted": 0,
        "submitted_order_count": 0 if row_blockers or env_blockers or fresh_candidate_blockers or authorization_blockers else len(rows),
        "blockers": env_blockers
        + authorization_blockers
        + (["paper_order_payload_missing_or_incomplete"] if row_blockers else [])
        + fresh_candidate_blockers
        + ([] if explicit_authorization else ["explicit_user_paper_authorization_record_missing"]),
        "rows": rows,
        "skipped_rows": skipped_rows,
        "omitted_missing_payload_authorization_rows": omitted_rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Record a bounded paper-only canary execution attempt.")
    parser.add_argument("--artifacts-dir", type=Path, default=Path("data/observe/artifacts"))
    parser.add_argument("--explicit-user-paper-authorization", action="store_true")
    args = parser.parse_args()
    artifact = build_artifact(
        artifacts_dir=args.artifacts_dir,
        explicit_authorization=args.explicit_user_paper_authorization,
    )
    args.artifacts_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = args.artifacts_dir / f"paper-only-canary-execution-{stamp}.json"
    path.write_text(json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({"artifact": str(path), "blockers": artifact["blockers"], "rows": len(artifact["rows"])}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
