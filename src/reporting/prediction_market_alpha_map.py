from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

_BLOCKERS = (
    "missing_candidate_key",
    "missing_family",
    "missing_venue",
    "missing_market_identity",
    "missing_public_source_provenance",
    "missing_executable_price",
    "fee_or_slippage_unavailable",
    "quote_freshness_not_ready",
    "fill_replay_missing",
    "ambiguous_resolution_rules",
    "mnpi_or_sensitive_source_risk",
    "thin_book_or_exit_liquidity_risk",
    "edge_unavailable",
)


def build_prediction_market_alpha_map_artifact(
    *,
    cycle_id: int,
    candidates: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    rows = tuple(_normalize_candidate(row) for row in candidates)
    blocker_counts: Counter[str] = Counter()
    family_counts: Counter[str] = Counter()
    ready_count = 0
    for row in rows:
        family = str(row.get("family", "") or "").strip()
        if family:
            family_counts[family] += 1
        blockers = row.get("blockers", ())
        if isinstance(blockers, Sequence) and not isinstance(blockers, (str, bytes, bytearray)):
            blocker_counts.update(str(blocker) for blocker in blockers)
        if row.get("paper_review_candidate") is True:
            ready_count += 1

    return {
        "schema_version": 1,
        "artifact_type": "prediction_market_alpha_map",
        "cycle_id": int(cycle_id),
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "candidate_count": len(rows),
        "paper_review_candidate_count": ready_count,
        "blocked_candidate_count": len(rows) - ready_count,
        "family_counts": _sorted_counts(family_counts),
        "blocker_counts": _sorted_counts(blocker_counts),
        "candidates": list(rows),
    }


def _normalize_candidate(row: Mapping[str, Any]) -> dict[str, Any]:
    candidate_key = _strict_text(row.get("candidate_key"))
    family = _strict_text(row.get("family"))
    venue = _strict_text(row.get("venue"))
    market_id = _strict_text(row.get("market_id", row.get("venue_market_id")))
    outcome_id = _strict_text(row.get("outcome_id", row.get("venue_token_id")))
    public_source_provenance = _strict_text(row.get("public_source_provenance"))
    best_bid = _finite_unit(row.get("best_bid"))
    best_ask = _finite_unit(row.get("best_ask"))
    depth_notional = _finite_positive(row.get("depth_notional", row.get("capacity_notional")))
    expected_edge_after_costs = _finite_number(row.get("expected_edge_after_costs"))
    expected_edge_after_costs_bps = _finite_number(row.get("expected_edge_after_costs_bps"))
    quote_freshness_ready = row.get("quote_freshness_ready") is True
    fill_replay_ready = row.get("fill_replay_ready") is True
    resolution_risk_status = _strict_text(row.get("resolution_risk_status"))
    fee_slippage_ready = row.get("fee_slippage_ready", True) is True
    mnpi_risk = row.get("mnpi_or_sensitive_source_risk") is True

    blockers: list[str] = []
    if not candidate_key:
        blockers.append("missing_candidate_key")
    if not family:
        blockers.append("missing_family")
    if not venue:
        blockers.append("missing_venue")
    if not market_id or not outcome_id:
        blockers.append("missing_market_identity")
    if not public_source_provenance:
        blockers.append("missing_public_source_provenance")
    if best_bid is None or best_ask is None or best_ask < best_bid:
        blockers.append("missing_executable_price")
    if not fee_slippage_ready:
        blockers.append("fee_or_slippage_unavailable")
    if not quote_freshness_ready:
        blockers.append("quote_freshness_not_ready")
    if not fill_replay_ready:
        blockers.append("fill_replay_missing")
    if resolution_risk_status and resolution_risk_status not in {"clear", "low"}:
        blockers.append("ambiguous_resolution_rules")
    if mnpi_risk:
        blockers.append("mnpi_or_sensitive_source_risk")
    if depth_notional is None or depth_notional <= 0.0:
        blockers.append("thin_book_or_exit_liquidity_risk")
    if expected_edge_after_costs is None and expected_edge_after_costs_bps is None:
        blockers.append("edge_unavailable")

    blockers.extend(_explicit_blockers(row.get("blockers")))
    unique_blockers = tuple(blocker for blocker in _BLOCKERS if blocker in set(blockers))
    candidate_ready = not unique_blockers

    normalized = dict(row)
    normalized.update(
        {
            "candidate_key": candidate_key,
            "family": family,
            "venue": venue,
            "market_id": market_id,
            "outcome_id": outcome_id,
            "public_source_provenance": public_source_provenance,
            "best_bid": best_bid,
            "best_ask": best_ask,
            "depth_notional": depth_notional or 0.0,
            "blockers": list(unique_blockers),
            "candidate_ready": candidate_ready,
            "paper_review_candidate": candidate_ready,
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        }
    )
    return normalized


def _strict_text(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    return raw.strip()


def _finite_number(raw: Any) -> float | None:
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value


def _finite_unit(raw: Any) -> float | None:
    value = _finite_number(raw)
    if value is None or value <= 0.0 or value > 1.0:
        return None
    return value


def _finite_positive(raw: Any) -> float | None:
    value = _finite_number(raw)
    if value is None or value <= 0.0:
        return None
    return value


def _explicit_blockers(raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes, bytearray)):
        return ()
    values: list[str] = []
    for item in raw:
        text = _strict_text(item)
        if text:
            values.append(text)
    return tuple(values)


def _sorted_counts(counter: Counter[str]) -> dict[str, int]:
    return {key: counter[key] for key in sorted(counter) if counter[key] > 0}
