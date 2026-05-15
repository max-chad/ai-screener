from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

_VALID_SIDES = {"above", "below"}
_REQUIRED_PROVENANCE = ("spot_price_source", "annualized_volatility_source", "now_ts_utc_source")


def build_crypto_outcome_pricing_artifact(
    *,
    cycle_id: int,
    probability_rows: Sequence[Mapping[str, Any]],
    fee_bps: float = 0.0,
    slippage_bps: float = 0.0,
    resolution_risk_haircut_bps: float = 0.0,
    min_edge_bps: float = 100.0,
) -> dict[str, Any]:
    candidates: list[dict[str, Any]] = []
    blocked_rows: list[dict[str, Any]] = []
    no_edge_rows: list[dict[str, Any]] = []

    for row in probability_rows:
        result = _evaluate_row(
            row,
            fee_bps=max(0.0, _number(fee_bps) or 0.0),
            slippage_bps=max(0.0, _number(slippage_bps) or 0.0),
            resolution_risk_haircut_bps=max(0.0, _number(resolution_risk_haircut_bps) or 0.0),
            min_edge_bps=max(0.0, _number(min_edge_bps) or 0.0),
        )
        status = result.get("status")
        if status == "candidate":
            candidates.append(result)
        elif status == "blocked":
            blocked_rows.append(result)
        elif status == "no_edge":
            no_edge_rows.append(result)

    blocker_counts: Counter[str] = Counter()
    for row in blocked_rows:
        blockers = row.get("blockers", ())
        if isinstance(blockers, Sequence) and not isinstance(blockers, (str, bytes, bytearray)):
            blocker_counts.update(str(blocker) for blocker in blockers)
    no_edge_reason_counts = Counter(str(row.get("reason", "unknown")) for row in no_edge_rows)
    return {
        "schema_version": 1,
        "artifact_type": "crypto_outcome_pricing",
        "cycle_id": int(cycle_id),
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "candidate_count": len(candidates),
        "blocked_count": len(blocked_rows),
        "no_edge_count": len(no_edge_rows),
        "blocker_counts": _sorted_counts(blocker_counts),
        "no_edge_reason_counts": _sorted_counts(no_edge_reason_counts),
        "candidates": candidates,
        "blocked_rows": blocked_rows,
        "no_edge_rows": no_edge_rows,
    }


def _evaluate_row(
    row: Mapping[str, Any],
    *,
    fee_bps: float,
    slippage_bps: float,
    resolution_risk_haircut_bps: float,
    min_edge_bps: float,
) -> dict[str, Any]:
    venue = _text(row.get("venue")) or "hyperliquid"
    market_id = _text(row.get("venue_market_id", row.get("market_id")))
    token_id = _text(row.get("venue_token_id", row.get("token_id")))
    side = _text(row.get("side")).lower()
    underlying = _text(row.get("underlying")).upper()
    expiry_ts = _positive(row.get("expiry_ts_utc"))
    target_price = _positive(row.get("target_price"))
    settlement_source = _text(row.get("settlement_source"))
    contract_class = _text(row.get("contract_class"))
    best_bid = _unit(row.get("best_bid"))
    best_ask = _unit(row.get("best_ask"))
    depth_notional = _positive(row.get("depth_notional"))
    diagnostic = row.get("probability_diagnostic")
    if not isinstance(diagnostic, Mapping):
        diagnostic = {}
    forecast_probability = _unit(diagnostic.get("forecast_probability"))
    input_provenance = diagnostic.get("input_provenance")
    if not isinstance(input_provenance, Mapping):
        input_provenance = {}

    blockers: list[str] = []
    if not market_id or not token_id:
        blockers.append("missing_candidate_identity")
    if contract_class != "priceBinary":
        blockers.append("invalid_contract_class")
    if side not in _VALID_SIDES:
        blockers.append("side_polarity_unknown")
    if not settlement_source:
        blockers.append("missing_settlement_source")
    if expiry_ts is None or target_price is None:
        blockers.append("missing_target_or_expiry")
    provenance = _public_source_provenance(input_provenance)
    if not provenance or diagnostic.get("probability_provenance_ready") is not True:
        blockers.append("missing_public_source_provenance")
    if forecast_probability is None or diagnostic.get("status") != "available":
        blockers.append("edge_unavailable")
    if row.get("executable_evidence") is not True or best_bid is None or best_ask is None or best_ask < best_bid:
        blockers.append("missing_executable_price")
    if depth_notional is None:
        blockers.append("thin_book_or_exit_liquidity_risk")

    unique_blockers = _unique(blockers)
    if unique_blockers:
        return _blocked(row, unique_blockers)

    assert forecast_probability is not None
    assert best_bid is not None
    assert best_ask is not None
    market_price = best_ask
    gross_edge_bps = (forecast_probability - market_price) * 10_000.0
    total_cost_bps = fee_bps + slippage_bps + resolution_risk_haircut_bps
    expected_edge_after_costs_bps = round(gross_edge_bps - total_cost_bps, 6)
    if expected_edge_after_costs_bps < min_edge_bps:
        return _no_edge(row, "true_no_model_edge_after_costs", expected_edge_after_costs_bps)

    candidate_key = f"crypto_timestamp_binary_pricing|{venue}|{market_id}|{token_id}|{side}"
    return {
        "status": "candidate",
        "candidate_key": candidate_key,
        "family": "crypto_timestamp_binary_pricing",
        "venue": venue,
        "market_id": market_id,
        "outcome_id": token_id,
        "asset_id": _text(row.get("asset_id")),
        "normalized_event_id": _text(row.get("normalized_event_id")),
        "side": side,
        "underlying": underlying,
        "expiry_ts_utc": expiry_ts,
        "target_price": target_price,
        "settlement_source": settlement_source,
        "contract_class": contract_class,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "depth_notional": depth_notional,
        "forecast_probability": forecast_probability,
        "expected_edge_after_costs_bps": expected_edge_after_costs_bps,
        "fee_bps": fee_bps,
        "slippage_bps": slippage_bps,
        "resolution_risk_haircut_bps": resolution_risk_haircut_bps,
        "public_source_provenance": provenance,
        "price_model_inputs": dict(diagnostic.get("price_model_inputs", {})) if isinstance(diagnostic.get("price_model_inputs"), Mapping) else {},
        "price_source": "best_bid_ask_depth",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def _blocked(row: Mapping[str, Any], blockers: Sequence[str]) -> dict[str, Any]:
    return {
        "status": "blocked",
        "venue": _text(row.get("venue")) or "hyperliquid",
        "market_id": _text(row.get("venue_market_id", row.get("market_id"))),
        "outcome_id": _text(row.get("venue_token_id", row.get("token_id"))),
        "blockers": list(blockers),
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def _no_edge(row: Mapping[str, Any], reason: str, edge_bps: float) -> dict[str, Any]:
    return {
        "status": "no_edge",
        "venue": _text(row.get("venue")) or "hyperliquid",
        "market_id": _text(row.get("venue_market_id", row.get("market_id"))),
        "outcome_id": _text(row.get("venue_token_id", row.get("token_id"))),
        "reason": reason,
        "expected_edge_after_costs_bps": edge_bps,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def _public_source_provenance(input_provenance: Mapping[Any, Any]) -> str:
    values: list[str] = []
    for field in _REQUIRED_PROVENANCE:
        value = _text(input_provenance.get(field))
        if not value:
            return ""
        values.append(value)
    return "|".join(values)


def _unique(values: Sequence[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    unique: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            unique.append(value)
    return tuple(unique)


def _text(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    return raw.strip()


def _number(raw: Any) -> float | None:
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value


def _positive(raw: Any) -> float | None:
    value = _number(raw)
    if value is None or value <= 0.0:
        return None
    return value


def _unit(raw: Any) -> float | None:
    value = _number(raw)
    if value is None or value <= 0.0 or value > 1.0:
        return None
    return value


def _sorted_counts(counter: Counter[str]) -> dict[str, int]:
    return {key: counter[key] for key in sorted(counter) if counter[key] > 0}
