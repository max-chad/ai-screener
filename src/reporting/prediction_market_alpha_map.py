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
    "missing_resolution_risk_term",
    "missing_manipulation_risk_term",
    "missing_mnpi_sensitive_source_risk_term",
    "missing_risk_terms",
    "manipulation_risk",
    "mnpi_or_sensitive_source_risk",
    "thin_book_or_exit_liquidity_risk",
    "edge_unavailable",
    "non_positive_edge",
)
_RISK_STATUSES = {"clear", "low"}
_ELEVATED_RISK_STATUSES = {"elevated", "high", "unknown", "blocked"}


def build_prediction_market_alpha_map_artifact(
    *,
    cycle_id: int,
    candidates: Sequence[Mapping[str, Any]] = (),
    no_edge_rows: Sequence[Mapping[str, Any]] = (),
    shortlist_limit: int = 3,
) -> dict[str, Any]:
    rows = tuple(_normalize_candidate(row) for row in candidates)
    ready_rows = sorted(
        (row for row in rows if row.get("paper_review_candidate") is True),
        key=lambda row: (_finite_number(row.get("alpha_score")) or 0.0, str(row.get("candidate_key", ""))),
        reverse=True,
    )
    positive_edge_rows = [row for row in rows if row.get("positive_edge_candidate") is True]
    limit = min(max(0, int(shortlist_limit)), 3)
    shortlist_candidates = [_shortlist_row(row) for row in ready_rows[:limit]]
    blocker_counts: Counter[str] = Counter()
    family_counts: Counter[str] = Counter()
    for row in rows:
        family = str(row.get("family", "") or "").strip()
        if family:
            family_counts[family] += 1
        blockers = row.get("blockers", ())
        if isinstance(blockers, Sequence) and not isinstance(blockers, (str, bytes, bytearray)):
            blocker_counts.update(str(blocker) for blocker in blockers)

    no_edge_reason_counts = Counter(
        _strict_text(row.get("reason")) or "unknown" for row in no_edge_rows if isinstance(row, Mapping)
    )
    return {
        "schema_version": 1,
        "artifact_type": "prediction_market_alpha_map",
        "cycle_id": int(cycle_id),
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "candidate_count": len(rows),
        "positive_edge_candidate_count": len(positive_edge_rows),
        "paper_review_candidate_count": len(ready_rows),
        "blocked_candidate_count": len(rows) - len(ready_rows),
        "family_counts": _sorted_counts(family_counts),
        "blocker_counts": _sorted_counts(blocker_counts),
        "top_alpha_score": shortlist_candidates[0]["alpha_score"] if shortlist_candidates else None,
        "paper_review_shortlist": {
            "ready": bool(shortlist_candidates),
            "candidate_limit": limit,
            "candidate_count": len(shortlist_candidates),
            "candidates": shortlist_candidates,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        "edge_proof_state": _edge_proof_state(
            positive_edge_rows=positive_edge_rows,
            positive_edge_count=len(positive_edge_rows),
            ready_count=len(ready_rows),
            blocked_count=len(rows) - len(ready_rows),
        ),
        "falsified_no_edge_state": {
            "no_edge_count": sum(no_edge_reason_counts.values()),
            "no_edge_reason_counts": _sorted_counts(no_edge_reason_counts),
        },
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
    positive_edge_candidate = (expected_edge_after_costs is not None and expected_edge_after_costs > 0.0) or (
        expected_edge_after_costs_bps is not None and expected_edge_after_costs_bps > 0.0
    )
    quote_freshness_ready = row.get("quote_freshness_ready") is True
    fill_replay_ready = _fill_replay_ready(row)
    resolution_risk_status = _strict_text(row.get("resolution_risk_status"))
    manipulation_risk_status = _manipulation_risk_status(row)
    fee_slippage_ready = row.get("fee_slippage_ready", True) is True
    mnpi_value = row.get("mnpi_or_sensitive_source_risk")
    mnpi_risk = mnpi_value is True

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
    if resolution_risk_status and resolution_risk_status not in _RISK_STATUSES:
        blockers.append("ambiguous_resolution_rules")
    risk_term_missing = False
    if not resolution_risk_status or resolution_risk_status not in _RISK_STATUSES:
        blockers.append("missing_resolution_risk_term")
        risk_term_missing = True
    if not manipulation_risk_status or manipulation_risk_status not in _RISK_STATUSES:
        blockers.append("missing_manipulation_risk_term")
        risk_term_missing = True
    if not isinstance(mnpi_value, bool):
        blockers.append("missing_mnpi_sensitive_source_risk_term")
        risk_term_missing = True
    if risk_term_missing:
        blockers.append("missing_risk_terms")
    if manipulation_risk_status in _ELEVATED_RISK_STATUSES:
        blockers.append("manipulation_risk")
    if mnpi_risk:
        blockers.append("mnpi_or_sensitive_source_risk")
    if depth_notional is None or depth_notional <= 0.0:
        blockers.append("thin_book_or_exit_liquidity_risk")
    if expected_edge_after_costs is None and expected_edge_after_costs_bps is None:
        blockers.append("edge_unavailable")
    elif not positive_edge_candidate:
        blockers.append("non_positive_edge")

    blockers.extend(_explicit_blockers(row.get("blockers")))
    unique_blockers = tuple(blocker for blocker in _BLOCKERS if blocker in set(blockers))
    candidate_ready = not unique_blockers
    alpha_score, confidence_reasons = _alpha_score(
        row,
        family=family,
        edge=expected_edge_after_costs,
        edge_bps=expected_edge_after_costs_bps,
        depth_notional=depth_notional,
        resolution_risk_status=resolution_risk_status,
        manipulation_risk_status=manipulation_risk_status,
        mnpi_risk=mnpi_risk,
    )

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
            "quote_freshness_ready": quote_freshness_ready,
            "fill_replay_ready": fill_replay_ready,
            "fill_replay_source": _strict_text(row.get("fill_replay_source")),
            "fill_replay_price": _finite_unit(row.get("fill_replay_price")),
            "fill_replay_notional": _finite_positive(row.get("fill_replay_notional")) or 0.0,
            "manipulation_risk_status": manipulation_risk_status,
            "manipulation_risk_source": _strict_text(row.get("manipulation_risk_source")),
            "wash_trading_check_passed": row.get("wash_trading_check_passed") is True,
            "thin_book_check_passed": row.get("thin_book_check_passed") is True,
            "blockers": list(unique_blockers),
            "primary_blocker": unique_blockers[0] if unique_blockers else None,
            "candidate_ready": candidate_ready,
            "positive_edge_candidate": positive_edge_candidate,
            "paper_review_candidate": candidate_ready,
            "alpha_score": alpha_score,
            "alpha_score_explanation": _score_explanation(family=family, edge_bps=expected_edge_after_costs_bps, depth_notional=depth_notional),
            "confidence_lowered_reasons": confidence_reasons,
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        }
    )
    return normalized


def _fill_replay_ready(row: Mapping[str, Any]) -> bool:
    if row.get("fill_replay_ready") is not True:
        return False
    if not _strict_text(row.get("fill_replay_source")):
        return False
    replay_price = _finite_unit(row.get("fill_replay_price"))
    replay_notional = _finite_positive(row.get("fill_replay_notional"))
    return replay_price is not None and replay_notional is not None


def _manipulation_risk_status(row: Mapping[str, Any]) -> str:
    status = _strict_text(row.get("manipulation_risk_status"))
    if status in _ELEVATED_RISK_STATUSES:
        return status
    if status not in _RISK_STATUSES:
        return ""
    if not _strict_text(row.get("manipulation_risk_source")):
        return ""
    if _generic_manipulation_risk_source(_strict_text(row.get("manipulation_risk_source"))):
        return ""
    if row.get("wash_trading_check_passed") is not True:
        return ""
    if row.get("thin_book_check_passed") is not True:
        return ""
    return status


def _generic_manipulation_risk_source(source: str) -> bool:
    normalized = " ".join(source.casefold().replace("_", " ").replace("-", " ").split())
    generic_values = {
        "placeholder",
        "todo",
        "tbd",
        "unknown",
        "none",
        "n/a",
        "na",
        "manual",
        "manual review",
        "configured fallback",
        "default",
        "generic",
    }
    generic_tokens = {"placeholder", "todo", "tbd", "unknown", "default", "generic"}
    return normalized in generic_values or any(token in normalized.split() for token in generic_tokens)


def _edge_proof_state(
    *,
    positive_edge_rows: Sequence[Mapping[str, Any]],
    positive_edge_count: int,
    ready_count: int,
    blocked_count: int,
) -> dict[str, Any]:
    positive_edge_blockers: Counter[str] = Counter()
    for row in positive_edge_rows:
        blockers = row.get("blockers", ())
        if isinstance(blockers, Sequence) and not isinstance(blockers, (str, bytes, bytearray)):
            positive_edge_blockers.update(str(blocker) for blocker in blockers)
    blocker_counts = _sorted_counts(positive_edge_blockers)
    if blocker_counts:
        status = "positive_edge_candidates_need_risk_fill_proof"
        required_terms = _required_proof_terms(blocker_counts)
        required_next_action = "prove_constraint_graph_edge_with_resolution_risk_freshness_fill_replay_offline"
    elif ready_count > 0:
        status = "paper_review_ready_edge_candidates"
        required_terms: list[str] = []
        required_next_action = "review_alpha_map_candidates_against_alternate_family_gate"
    elif positive_edge_count > 0:
        status = "positive_edge_candidates_need_risk_fill_proof"
        required_terms = _required_proof_terms(blocker_counts)
        required_next_action = "prove_constraint_graph_edge_with_resolution_risk_freshness_fill_replay_offline"
    else:
        status = "no_positive_edge_candidates_materialized"
        required_terms = ["positive_after_cost_edge"]
        required_next_action = "expand_or_falsify_next_prediction_market_alpha_family_offline"
    return {
        "status": status,
        "positive_edge_candidate_count": int(positive_edge_count),
        "paper_review_candidate_count": int(ready_count),
        "blocked_candidate_count": int(blocked_count),
        "positive_edge_blocker_counts": blocker_counts,
        "required_proof_terms": required_terms,
        "required_next_action": required_next_action,
        "proof_frontier_candidates": _proof_frontier_candidates(positive_edge_rows),
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def _proof_frontier_candidates(positive_edge_rows: Sequence[Mapping[str, Any]], *, limit: int = 3) -> list[dict[str, Any]]:
    blocked_rows = [
        row
        for row in positive_edge_rows
        if isinstance(row.get("blockers"), Sequence)
        and not isinstance(row.get("blockers"), (str, bytes, bytearray))
        and row.get("blockers")
    ]
    ranked = sorted(
        blocked_rows,
        key=lambda row: (_finite_number(row.get("alpha_score")) or 0.0, str(row.get("candidate_key") or "")),
        reverse=True,
    )
    frontier: list[dict[str, Any]] = []
    for row in ranked[: max(0, min(int(limit), 3))]:
        blockers = [str(blocker) for blocker in row.get("blockers", []) if str(blocker)]
        proof_terms = _required_proof_terms(Counter(blockers))
        frontier.append(
            {
                "candidate_key": _strict_text(row.get("candidate_key")),
                "family": _strict_text(row.get("family")),
                "venue": _strict_text(row.get("venue")),
                "market_id": _strict_text(row.get("market_id")),
                "outcome_id": _strict_text(row.get("outcome_id")),
                "alpha_score": _finite_number(row.get("alpha_score")),
                "expected_edge_after_costs_bps": _finite_number(row.get("expected_edge_after_costs_bps")),
                "blockers": blockers,
                "required_proof_terms": proof_terms,
                "primary_next_proof_term": proof_terms[0] if proof_terms else None,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
            }
        )
    return frontier


def _required_proof_terms(blocker_counts: Mapping[str, int]) -> list[str]:
    terms: list[str] = []
    if "missing_executable_price" in blocker_counts or "thin_book_or_exit_liquidity_risk" in blocker_counts:
        terms.append("executable_price_depth")
    if "fee_or_slippage_unavailable" in blocker_counts:
        terms.append("fee_slippage")
    if "quote_freshness_not_ready" in blocker_counts:
        terms.append("quote_freshness")
    if "ambiguous_resolution_rules" in blocker_counts or "missing_resolution_risk_term" in blocker_counts:
        terms.append("resolution_risk")
    if "manipulation_risk" in blocker_counts or "missing_manipulation_risk_term" in blocker_counts:
        terms.append("manipulation_risk")
    if "mnpi_or_sensitive_source_risk" in blocker_counts or "missing_mnpi_sensitive_source_risk_term" in blocker_counts:
        terms.append("mnpi_sensitive_source_risk")
    if "missing_risk_terms" in blocker_counts and not any(
        term in terms for term in ("resolution_risk", "manipulation_risk", "mnpi_sensitive_source_risk")
    ):
        terms.extend(["resolution_risk", "manipulation_risk"])
    if "fill_replay_missing" in blocker_counts:
        terms.append("fill_replay")
    if not terms:
        terms.append("positive_after_cost_edge")
    return terms


def _alpha_score(
    row: Mapping[str, Any],
    *,
    family: str,
    edge: float | None,
    edge_bps: float | None,
    depth_notional: float | None,
    resolution_risk_status: str,
    manipulation_risk_status: str,
    mnpi_risk: bool,
) -> tuple[float, list[str]]:
    confidence_reasons: list[str] = []
    logical_constraint = 1.0 if family == "constraint_violation" else 0.0
    source_staleness = _bounded_score(row.get("public_source_staleness_score"))
    if source_staleness is None:
        source_staleness = 0.0
        confidence_reasons.append("public_source_staleness_missing")
    model_edge = _edge_score(edge=edge, edge_bps=edge_bps)
    liquidity = min((depth_notional or 0.0) / 500.0, 1.0)
    cross_venue = 1.0 if row.get("cross_venue_confirmed") is True else 0.0
    resolution_penalty = 0.0 if resolution_risk_status in _RISK_STATUSES else 1.0
    manipulation_penalty = 1.0 if manipulation_risk_status in _ELEVATED_RISK_STATUSES else 0.0
    mnpi_penalty = 1.0 if mnpi_risk else 0.0
    exit_liquidity_penalty = 0.0 if (depth_notional or 0.0) >= 100.0 else 1.0
    score = (
        2.0 * logical_constraint
        + 1.5 * source_staleness
        + 1.2 * model_edge
        + 1.0 * liquidity
        + 0.8 * cross_venue
        - 1.5 * resolution_penalty
        - 1.2 * manipulation_penalty
        - 1.0 * mnpi_penalty
        - 0.8 * exit_liquidity_penalty
    )
    return round(score, 6), confidence_reasons


def _edge_score(*, edge: float | None, edge_bps: float | None) -> float:
    if edge_bps is not None:
        return max(0.0, min(edge_bps / 1_000.0, 1.0))
    if edge is not None:
        return max(0.0, min(edge / 0.10, 1.0))
    return 0.0


def _bounded_score(raw: Any) -> float | None:
    value = _finite_number(raw)
    if value is None:
        return None
    return max(0.0, min(value, 1.0))


def _shortlist_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "candidate_key": row.get("candidate_key", ""),
        "family": row.get("family", ""),
        "venue": row.get("venue", ""),
        "market_id": row.get("market_id", ""),
        "outcome_id": row.get("outcome_id", ""),
        "alpha_score": row.get("alpha_score"),
        "expected_edge_after_costs_bps": row.get("expected_edge_after_costs_bps"),
        "depth_notional": row.get("depth_notional"),
        "confidence_lowered_reasons": row.get("confidence_lowered_reasons", []),
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def _score_explanation(*, family: str, edge_bps: float | None, depth_notional: float | None) -> dict[str, Any]:
    return {
        "triage_only_not_authorization": True,
        "family": family,
        "edge_bps": edge_bps,
        "depth_notional": depth_notional or 0.0,
    }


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
