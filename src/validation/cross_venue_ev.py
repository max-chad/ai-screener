from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import datetime
from typing import Any


_ALLOWED_SOURCE_SCHEMA = "cross_venue_outcome_arbitrage_v1"
_ALLOWED_FEE_STATES = {
    "known_zero_fee",
    "market_fee",
    "category_fee",
    "token_specific_fee",
    "fallback_fee",
    "missing_fee",
}
_BLOCKING_FEE_STATES = {"fallback_fee", "missing_fee"}
_REQUIRED_FEE_MECHANICS_FIELDS = (
    "venue",
    "fee_schedule_id",
    "fee_side",
    "fee_formula",
    "fee_currency",
    "fee_rounding_mode",
    "fee_minimum",
    "settlement_fee",
    "redemption_fee",
    "gas_or_chain_cost_estimate",
    "withdrawal_or_transfer_cost_if_applicable",
    "rebate_bps",
    "fee_source_url_or_artifact",
    "fee_last_verified_at",
)


def _normalize_fee_state(value: Any) -> str:
    state = str(value or "").strip().lower()
    return state if state in _ALLOWED_FEE_STATES else "missing_fee"


def _fee_provenance_ready(fee_state: str) -> bool:
    return fee_state not in _BLOCKING_FEE_STATES


def _fee_mechanics_ready(row: Mapping[str, Any], fee_state: str) -> bool:
    mechanics = row.get("fee_mechanics")
    if not isinstance(mechanics, Mapping):
        return False
    if any(field not in mechanics for field in _REQUIRED_FEE_MECHANICS_FIELDS):
        return False

    required_text_fields = (
        "venue",
        "fee_schedule_id",
        "fee_formula",
        "fee_currency",
        "fee_rounding_mode",
        "fee_source_url_or_artifact",
        "fee_last_verified_at",
    )
    for field in required_text_fields:
        value = str(mechanics.get(field) or "").strip().lower()
        if value in {"", "missing", "unknown", "fallback_config", "fee_schedule_artifact", "artifact_runtime"}:
            return False
    if not _well_formed_fee_source(mechanics.get("fee_source_url_or_artifact")):
        return False
    if not _well_formed_verified_at(mechanics.get("fee_last_verified_at")):
        return False

    fee_side = str(mechanics.get("fee_side") or "").strip().lower()
    if fee_side not in {"maker", "taker"}:
        return False

    numeric_fields = (
        "fee_minimum",
        "settlement_fee",
        "redemption_fee",
        "gas_or_chain_cost_estimate",
        "withdrawal_or_transfer_cost_if_applicable",
        "rebate_bps",
        "taker_fee_bps",
    )
    if any(_finite_float(mechanics.get(field)) is None for field in numeric_fields):
        return False
    return _fee_provenance_ready(fee_state)


def _well_formed_fee_source(value: Any) -> bool:
    source = str(value or "").strip()
    lowered = source.lower()
    if lowered.startswith(("https://", "http://")) and "." in lowered.split("://", 1)[1]:
        return True
    return lowered.startswith("artifacts/") and lowered.endswith((".json", ".jsonl")) and ".." not in lowered


def _well_formed_verified_at(value: Any) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def _row_fee_provenance_ready(row: Mapping[str, Any], fee_state: str) -> bool:
    return (
        row.get("fee_provenance_ready") is True
        and _fee_provenance_ready(fee_state)
        and _finite_float(row.get("fee_bps")) is not None
        and _fee_mechanics_ready(row, fee_state)
    )


def _fee_provenance_block_reason(row: Mapping[str, Any], fee_state: str) -> str | None:
    if _row_fee_provenance_ready(row, fee_state):
        return None
    return fee_state if fee_state in _BLOCKING_FEE_STATES else "fee_provenance_not_ready"


def build_cross_venue_ev_artifact(
    cross_venue_arbitrage_artifact: Mapping[str, Any],
    *,
    min_after_cost_edge_bps: float = 0.0,
) -> dict[str, Any]:
    """Build advisory-only after-cost EV diagnostics for cross-venue paper rows.

    This validates and annotates the paper-only cross-venue arbitrage artifact. It
    deliberately does not create scanner signals, runtime-policy inputs, or live
    execution candidates.
    """

    source = dict(cross_venue_arbitrage_artifact)
    source_guardrail_reason = _source_guardrail_block_reason(source)
    rows = list(source.get("rows") or [])
    artifact_rows = [
        _ev_row(row, source_guardrail_reason=source_guardrail_reason, min_after_cost_edge_bps=min_after_cost_edge_bps)
        for row in rows
        if isinstance(row, Mapping)
    ]
    blocked_reasons = Counter(row["blocked_reason"] for row in artifact_rows if row["blocked_reason"] is not None)
    fee_states = Counter(str(row.get("fee_state") or "missing_fee") for row in artifact_rows)
    fee_provenance_blocked_count = sum(1 for row in artifact_rows if row.get("fee_provenance_ready") is False)
    ev_available_count = sum(1 for row in artifact_rows if row["ev_available"])
    positive_after_cost_count = sum(1 for row in artifact_rows if row["positive_after_cost"] is True)
    source_blocked_reason_counts = _coerce_count_mapping(source.get("blocked_reason_counts"))
    coverage_reason_counts = _coverage_reason_counts(
        source_blocked_reason_counts=source_blocked_reason_counts,
        ev_blocked_reason_counts=blocked_reasons,
    )

    return {
        "schema": "cross_venue_ev_v1",
        "source_schema": source.get("schema"),
        "source_pair_count": _safe_int(source.get("pair_count")),
        "source_exact_pair_count": _safe_int(source.get("exact_pair_count")),
        "source_opportunity_count": _safe_int(source.get("opportunity_count")),
        "source_blocked_reason_counts": source_blocked_reason_counts,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "generates_signals": False,
        "all_mids_executable_evidence": False,
        "requires_exact_equivalence": True,
        "compare_only": True,
        "price_source": "best_bid_ask_depth",
        "min_after_cost_edge_bps": float(min_after_cost_edge_bps),
        "row_count": len(artifact_rows),
        "ev_available_count": ev_available_count,
        "ev_unavailable_count": max(0, len(artifact_rows) - ev_available_count),
        "positive_after_cost_count": positive_after_cost_count,
        "blocked_count": sum(blocked_reasons.values()),
        "blocked_reason_counts": dict(sorted(blocked_reasons.items())),
        "coverage_reason_counts": coverage_reason_counts,
        "fee_state_counts": dict(sorted(fee_states.items())),
        "fee_provenance_blocked_count": fee_provenance_blocked_count,
        "requires_fee_provenance": True,
        "rows": artifact_rows,
    }


def _safe_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _coerce_count_mapping(value: Any) -> dict[str, int]:
    if not isinstance(value, Mapping):
        return {}
    counts: dict[str, int] = {}
    for raw_key, raw_count in value.items():
        key = str(raw_key or "").strip()
        count = _safe_int(raw_count)
        if key and count > 0:
            counts[key] = counts.get(key, 0) + count
    return dict(sorted(counts.items()))


def _coverage_reason_counts(
    *,
    source_blocked_reason_counts: Mapping[str, int],
    ev_blocked_reason_counts: Mapping[str, int],
) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for reason, count in source_blocked_reason_counts.items():
        counts[_coverage_reason_for_blocker(reason)] += count
    for reason, count in ev_blocked_reason_counts.items():
        counts[_coverage_reason_for_blocker(reason)] += count
    return {key: counts[key] for key in sorted(counts)}


def _coverage_reason_for_blocker(reason: str) -> str:
    if reason == "non_exact_equivalence":
        return "no_exact_equivalence"
    if reason in {
        "stale_quote",
        "future_quote",
        "missing_quote_freshness",
        "invalid_quote_freshness",
        "stale_quote_freshness",
    }:
        return "stale_quote"
    if reason == "missing_two_sided_book":
        return "one_sided_book"
    if reason in {"insufficient_capacity", "missing_capacity"}:
        return "insufficient_notional"
    if reason in {"missing_fee_model", "missing_fee"}:
        return "missing_fee"
    if reason == "fallback_fee":
        return "fallback_fee"
    if reason == "fee_provenance_not_ready":
        return "missing_fee"
    if reason == "non_positive_after_cost_edge":
        return "negative_after_cost_edge"
    if reason.startswith("source_") or reason.startswith("row_"):
        return "guardrail_blocked"
    return str(reason or "unknown")


def _source_guardrail_block_reason(source: Mapping[str, Any]) -> str | None:
    if source.get("schema") != _ALLOWED_SOURCE_SCHEMA:
        return "unsupported_source_schema"
    if source.get("advisory_only") is not True:
        return "source_not_advisory_only"
    if source.get("not_for_runtime_policy") is not True:
        return "source_may_affect_runtime_policy"
    if source.get("generates_signals") is not False:
        return "source_generates_signals"
    if source.get("all_mids_executable_evidence") is not False:
        return "source_all_mids_executable"
    if source.get("requires_exact_equivalence") is not True:
        return "source_does_not_require_exact_equivalence"
    return None


def _ev_row(
    row: Mapping[str, Any],
    *,
    source_guardrail_reason: str | None,
    min_after_cost_edge_bps: float,
) -> dict[str, Any]:
    blocked_reason = source_guardrail_reason or _row_block_reason(row, min_after_cost_edge_bps=min_after_cost_edge_bps)
    fee_state = _normalize_fee_state(row.get("fee_state"))
    fee_provenance_ready = _row_fee_provenance_ready(row, fee_state)
    quote_freshness_ready, quote_age_seconds, max_quote_age_seconds = _quote_freshness_state(row)
    after_cost_edge = _finite_float(row.get("after_cost_edge"))
    capacity_notional = _finite_float(row.get("capacity_notional"))
    net_edge_bps = round(after_cost_edge * 10_000.0, 8) if blocked_reason is None and after_cost_edge is not None else None
    expected_net_notional_edge = (
        round(after_cost_edge * capacity_notional, 12)
        if blocked_reason is None and after_cost_edge is not None and capacity_notional is not None
        else None
    )
    ev_available = blocked_reason is None
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "generates_signals": False,
        "all_mids_executable_evidence": False,
        "compare_only": True,
        "price_source": row.get("price_source", "best_bid_ask_depth"),
        "paper_trade_allowed": row.get("paper_trade_allowed") is True,
        "ev_available": ev_available,
        "positive_after_cost": bool(ev_available and net_edge_bps is not None and net_edge_bps > min_after_cost_edge_bps),
        "blocked_reason": blocked_reason,
        "equivalence_class": row.get("equivalence_class"),
        "arbitrage_type": row.get("arbitrage_type"),
        "buy_venue": row.get("buy_venue"),
        "sell_venue": row.get("sell_venue"),
        "buy_price": _finite_float(row.get("buy_price")),
        "sell_price": _finite_float(row.get("sell_price")),
        "fee_cost": _finite_float(row.get("fee_cost")),
        "fee_bps": _finite_float(row.get("fee_bps")),
        "fee_source": str(row.get("fee_source") or "missing"),
        "fee_model_available": _finite_float(row.get("fee_cost")) is not None,
        "fee_state": fee_state,
        "fee_provenance_ready": fee_provenance_ready,
        "fee_provenance_reason": str(row.get("fee_provenance_reason") or "missing"),
        "fee_mechanics": dict(row.get("fee_mechanics") or {}) if isinstance(row.get("fee_mechanics"), Mapping) else {},
        "quote_freshness_ready": quote_freshness_ready,
        "quote_age_seconds": quote_age_seconds,
        "max_quote_age_seconds": max_quote_age_seconds,
        "after_cost_edge": after_cost_edge,
        "net_edge_per_share": after_cost_edge if ev_available else None,
        "net_edge_bps": net_edge_bps,
        "capacity_notional": capacity_notional,
        "expected_net_notional_edge": expected_net_notional_edge,
    }


def _row_block_reason(row: Mapping[str, Any], *, min_after_cost_edge_bps: float) -> str | None:
    if row.get("paper_trade_allowed") is not True:
        return str(row.get("blocked_reason") or "paper_trade_not_allowed")
    if row.get("equivalence_class") != "EXACT":
        return "non_exact_equivalence"
    if row.get("generates_signals") is not False:
        return "row_generates_signals"
    if row.get("not_for_runtime_policy") is not True:
        return "row_may_affect_runtime_policy"
    if row.get("all_mids_executable_evidence") is not False:
        return "row_all_mids_executable"
    fee_cost = _finite_float(row.get("fee_cost"))
    if fee_cost is None:
        return "missing_fee_model"
    fee_state = _normalize_fee_state(row.get("fee_state"))
    fee_block_reason = _fee_provenance_block_reason(row, fee_state)
    if fee_block_reason is not None:
        return fee_block_reason
    quote_freshness_block_reason = _quote_freshness_block_reason(row)
    if quote_freshness_block_reason is not None:
        return quote_freshness_block_reason
    after_cost_edge = _finite_float(row.get("after_cost_edge"))
    if after_cost_edge is None or after_cost_edge * 10_000.0 <= min_after_cost_edge_bps:
        return "non_positive_after_cost_edge"
    capacity = _finite_float(row.get("capacity_notional"))
    if capacity is None or capacity <= 0.0:
        return "missing_capacity"
    return None


def _quote_freshness_state(row: Mapping[str, Any]) -> tuple[bool, float | None, float | None]:
    age = _finite_float(row.get("quote_age_seconds"))
    max_age = _finite_float(row.get("max_quote_age_seconds"))
    ready = _quote_freshness_block_reason(row) is None
    return ready, age, max_age


def _quote_freshness_block_reason(row: Mapping[str, Any]) -> str | None:
    if row.get("quote_freshness_ready") is not True:
        return "missing_quote_freshness"
    age = _finite_float(row.get("quote_age_seconds"))
    max_age = _finite_float(row.get("max_quote_age_seconds"))
    if age is None or max_age is None or max_age <= 0.0:
        return "missing_quote_freshness"
    if age < 0.0:
        return "invalid_quote_freshness"
    if age > max_age:
        return "stale_quote_freshness"
    return None


def _finite_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number
