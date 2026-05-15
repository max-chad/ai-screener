from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any


def build_polymarket_constraint_graph_artifact(
    *,
    cycle_id: int,
    rows: Sequence[Mapping[str, Any]],
    min_edge_bps: float = 100.0,
) -> dict[str, Any]:
    grouped: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        event_id = _text(row.get("event_id", row.get("normalized_event_id")))
        relation_group = _text(row.get("relation_group", event_id))
        if event_id and relation_group:
            grouped[(event_id, relation_group)].append(row)

    candidates: list[dict[str, Any]] = []
    no_edge_rows: list[dict[str, Any]] = []
    blocked_rows: list[dict[str, Any]] = []

    for (event_id, relation_group), group_rows in sorted(grouped.items()):
        basket = _evaluate_basket(
            event_id=event_id,
            relation_group=relation_group,
            rows=group_rows,
            min_edge_bps=min_edge_bps,
        )
        _append_result(basket, candidates, no_edge_rows, blocked_rows)

        threshold = _evaluate_threshold_monotonicity(
            event_id=event_id,
            relation_group=relation_group,
            rows=group_rows,
            min_edge_bps=min_edge_bps,
        )
        _append_result(threshold, candidates, no_edge_rows, blocked_rows)

    blocker_counts: Counter[str] = Counter()
    for row in blocked_rows:
        blockers = row.get("blockers", ())
        if isinstance(blockers, Sequence) and not isinstance(blockers, (str, bytes, bytearray)):
            blocker_counts.update(str(blocker) for blocker in blockers)
        else:
            blocker_counts[str(row.get("blocker", "unknown"))] += 1
    no_edge_reason_counts = Counter(str(row["reason"]) for row in no_edge_rows)
    return {
        "schema_version": 1,
        "artifact_type": "polymarket_constraint_graph",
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


def _append_result(
    result: dict[str, Any] | None,
    candidates: list[dict[str, Any]],
    no_edge_rows: list[dict[str, Any]],
    blocked_rows: list[dict[str, Any]],
) -> None:
    if result is None:
        return
    status = result.get("status")
    if status == "candidate":
        candidates.append(result)
    elif status == "blocked":
        blocked_rows.append(result)
    elif status == "no_edge":
        no_edge_rows.append(result)


def _evaluate_basket(
    *,
    event_id: str,
    relation_group: str,
    rows: Sequence[Mapping[str, Any]],
    min_edge_bps: float,
) -> dict[str, Any] | None:
    if len(rows) < 3:
        return None
    row_blockers = _row_blockers(rows)
    if row_blockers:
        return _blocked(event_id, relation_group, "multi_outcome_underround", row_blockers)
    if not all(row.get("basket_complete") is True for row in rows):
        return _blocked(event_id, relation_group, "multi_outcome_underround", ("constraint_not_exact",))
    expected_counts = {_positive_int(row.get("expected_outcome_count")) for row in rows}
    if len(expected_counts) != 1 or expected_counts == {None} or next(iter(expected_counts)) != len(rows):
        return _blocked(event_id, relation_group, "multi_outcome_underround", ("constraint_not_exact",))
    prices = [_unit(row.get("best_ask")) for row in rows]
    if any(price is None for price in prices):
        return _blocked(event_id, relation_group, "multi_outcome_underround", ("missing_executable_price",))
    ask_sum = sum(price for price in prices if price is not None)
    edge_bps = max(0.0, (1.0 - ask_sum) * 10_000.0)
    if edge_bps < min_edge_bps:
        return _no_edge(event_id, relation_group, "multi_outcome_underround", "true_no_constraint_violation_after_costs")
    return {
        "status": "candidate",
        "candidate_key": _candidate_key(event_id, relation_group, "multi_outcome_underround"),
        "family": "constraint_violation",
        "constraint_type": "multi_outcome_underround",
        "venue": "polymarket",
        "event_id": event_id,
        "relation_group": relation_group,
        "market_ids": [_text(row.get("market_id")) for row in rows],
        "expected_edge_after_costs_bps": round(edge_bps, 6),
        "price_source": "best_bid_ask_depth",
        "public_source_provenance": "polymarket_gamma_event",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def _evaluate_threshold_monotonicity(
    *,
    event_id: str,
    relation_group: str,
    rows: Sequence[Mapping[str, Any]],
    min_edge_bps: float,
) -> dict[str, Any] | None:
    threshold_rows = [row for row in rows if _number(row.get("threshold")) is not None]
    if len(threshold_rows) < 2:
        return None
    row_blockers = _row_blockers(threshold_rows)
    predicates = {_text(row.get("threshold_predicate")) for row in threshold_rows}
    if predicates != {"gt"}:
        row_blockers = (*row_blockers, "side_polarity_unknown")
    if row_blockers:
        return _blocked(event_id, relation_group, "threshold_monotonicity_violation", row_blockers)
    threshold_rows = sorted(threshold_rows, key=lambda row: _number(row.get("threshold")) or 0.0)
    best: dict[str, Any] | None = None
    best_edge = 0.0
    for low, high in zip(threshold_rows, threshold_rows[1:]):
        low_ask = _unit(low.get("best_ask"))
        high_bid = _unit(high.get("best_bid"))
        if low_ask is None or high_bid is None:
            return _blocked(event_id, relation_group, "threshold_monotonicity_violation", ("missing_executable_price",))
        edge_bps = max(0.0, (high_bid - low_ask) * 10_000.0)
        if edge_bps > best_edge:
            best_edge = edge_bps
            best = {
                "status": "candidate",
                "candidate_key": _candidate_key(event_id, relation_group, "threshold_monotonicity_violation"),
                "family": "constraint_violation",
                "constraint_type": "threshold_monotonicity_violation",
                "venue": "polymarket",
                "event_id": event_id,
                "relation_group": relation_group,
                "long_market_id": _text(low.get("market_id")),
                "short_market_id": _text(high.get("market_id")),
                "low_threshold": _number(low.get("threshold")),
                "high_threshold": _number(high.get("threshold")),
                "expected_edge_after_costs_bps": round(edge_bps, 6),
                "price_source": "best_bid_ask_depth",
                "public_source_provenance": "polymarket_gamma_event",
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
            }
    if best is None or best_edge < min_edge_bps:
        return _no_edge(event_id, relation_group, "threshold_monotonicity_violation", "true_no_constraint_violation_after_costs")
    return best


def _blocked(event_id: str, relation_group: str, constraint_type: str, blockers: Sequence[str]) -> dict[str, Any]:
    blocker_list = [_text(blocker) for blocker in blockers if _text(blocker)]
    return {
        "status": "blocked",
        "event_id": event_id,
        "relation_group": relation_group,
        "constraint_type": constraint_type,
        "blocker": blocker_list[0] if blocker_list else "unknown",
        "blockers": blocker_list or ["unknown"],
    }


def _no_edge(event_id: str, relation_group: str, constraint_type: str, reason: str) -> dict[str, Any]:
    return {
        "status": "no_edge",
        "event_id": event_id,
        "relation_group": relation_group,
        "constraint_type": constraint_type,
        "reason": reason,
    }


def _candidate_key(event_id: str, relation_group: str, constraint_type: str) -> str:
    return f"constraint_violation|polymarket|{event_id}|{relation_group}|{constraint_type}"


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


def _unit(raw: Any) -> float | None:
    value = _number(raw)
    if value is None or value <= 0.0 or value > 1.0:
        return None
    return value


def _row_blockers(rows: Sequence[Mapping[str, Any]]) -> tuple[str, ...]:
    blockers: list[str] = []
    for row in rows:
        if not _text(row.get("market_id")) or not _text(row.get("outcome_id")):
            blockers.append("missing_candidate_identity")
        if not _text(row.get("public_source_provenance")):
            blockers.append("missing_public_source_provenance")
        if not _text(row.get("rules_source")):
            blockers.append("missing_rules_provenance")
        if _positive(row.get("depth_notional")) is None:
            blockers.append("thin_book_or_exit_liquidity_risk")
    seen: set[str] = set()
    unique: list[str] = []
    for blocker in blockers:
        if blocker not in seen:
            seen.add(blocker)
            unique.append(blocker)
    return tuple(unique)


def _positive_int(raw: Any) -> int | None:
    value = _number(raw)
    if value is None or value <= 0 or not float(value).is_integer():
        return None
    return int(value)


def _positive(raw: Any) -> float | None:
    value = _number(raw)
    if value is None or value <= 0.0:
        return None
    return value


def _sorted_counts(counter: Counter[str]) -> dict[str, int]:
    return {key: counter[key] for key in sorted(counter) if counter[key] > 0}
