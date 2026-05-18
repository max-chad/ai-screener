from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from src.clients.polymarket_constraints import summarize_probability_book_quote


def materialize_polymarket_constraint_graph_source_rows(
    *,
    cycle_id: int,
    bundles: Sequence[Mapping[str, Any]],
    max_rows: int = 500,
) -> dict[str, Any]:
    """Build advisory constraint-graph source rows from already-collected PM bundles.

    This deliberately uses only executable order-book quotes from the observe bundle.
    Gamma outcome prices/last trade fields are metadata only and must not become
    source-row evidence for edge calculations.
    """

    rows: list[dict[str, Any]] = []
    skipped_bundle_count = 0
    skipped_token_count = 0
    skip_reason_counts: Counter[str] = Counter()
    rules_source_status_counts: Counter[str] = Counter()
    source_materialization_counts: Counter[str] = Counter()
    limit = max(0, int(max_rows))

    for bundle in bundles:
        if len(rows) >= limit:
            break
        if not isinstance(bundle, Mapping):
            skipped_bundle_count += 1
            skip_reason_counts["malformed_bundle"] += 1
            continue
        market = bundle.get("market")
        token_data = bundle.get("token_data")
        if not isinstance(market, Mapping) or not isinstance(token_data, Mapping):
            skipped_bundle_count += 1
            skip_reason_counts["missing_market_or_token_data"] += 1
            continue

        market_id = _text(market.get("id", market.get("market_id")))
        event_id = _text(market.get("event_id", market.get("eventId")))
        if not market_id or not event_id:
            skipped_bundle_count += 1
            skip_reason_counts["missing_event_or_market_identity"] += 1
            continue
        relation_group = _text(
            market.get(
                "relation_group",
                market.get("constraint_relation_group", market.get("event_slug", market.get("eventSlug", event_id))),
            )
        )
        outcomes = _text_sequence(market.get("outcomes", market.get("outcome_names")))
        tokens = _text_sequence(market.get("clob_token_ids", market.get("clobTokenIds")))
        if not tokens:
            skipped_bundle_count += 1
            skip_reason_counts["missing_token_identity"] += 1
            continue
        rules_source, rules_source_status, accepted_source_field, source_materialization = _market_rules_source_evidence(market)
        rules_text = _text(market.get("rules_text", market.get("rules")))

        for index, token_id in enumerate(tokens):
            if len(rows) >= limit:
                break
            token_payload = token_data.get(token_id)
            if not isinstance(token_payload, Mapping):
                skipped_token_count += 1
                skip_reason_counts["missing_token_quote"] += 1
                continue
            book = token_payload.get("book")
            quote = summarize_probability_book_quote(book)
            if not quote.executable_quote or quote.best_bid is None or quote.best_ask is None:
                skipped_token_count += 1
                skip_reason_counts["non_executable_book"] += 1
                continue
            depth_notional = _best_ask_notional(book, best_ask=quote.best_ask)
            if depth_notional is None:
                skipped_token_count += 1
                skip_reason_counts["missing_executable_depth"] += 1
                continue
            expected_count = _positive_int(market.get("expected_outcome_count", market.get("event_market_count")))
            rules_source_status_counts[rules_source_status] += 1
            source_materialization_counts[source_materialization] += 1
            rows.append(
                {
                    "venue": "polymarket",
                    "event_id": event_id,
                    "relation_group": relation_group or event_id,
                    "market_id": market_id,
                    "outcome_id": token_id,
                    "outcome_label": outcomes[index] if index < len(outcomes) else token_id,
                    "best_bid": round(float(quote.best_bid), 10),
                    "best_ask": round(float(quote.best_ask), 10),
                    "depth_notional": round(depth_notional, 6),
                    "public_source_provenance": "polymarket_gamma_event",
                    "rules_source": rules_source,
                    "rules_source_status": rules_source_status,
                    "rules_source_materialization": source_materialization,
                    "accepted_source_field": accepted_source_field,
                    "rules_text_available": bool(rules_text),
                    "rules_text_excerpt": _excerpt(rules_text),
                    "basket_complete": market.get("basket_complete") is True,
                    "expected_outcome_count": expected_count,
                    "threshold": _number(market.get("threshold")),
                    "threshold_predicate": _text(market.get("threshold_predicate")),
                    "quote_freshness_ready": True,
                    "fill_replay_ready": False,
                    "resolution_risk_status": "",
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                }
            )

    return {
        "schema": "polymarket_constraint_graph_source_rows_v2",
        "artifact_type": "polymarket_constraint_graph_source_rows",
        "cycle_id": int(cycle_id),
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "source_row_count": len(rows),
        "skipped_bundle_count": skipped_bundle_count,
        "skipped_token_count": skipped_token_count,
        "skip_reason_counts": _sorted_counts(skip_reason_counts),
        "rules_source_status_counts": _sorted_counts(rules_source_status_counts),
        "source_materialization_counts": _sorted_counts(source_materialization_counts),
        "rows": rows,
    }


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

        binary_complement = _evaluate_binary_complement(
            event_id=event_id,
            relation_group=relation_group,
            rows=group_rows,
            min_edge_bps=min_edge_bps,
        )
        _append_result(binary_complement, candidates, no_edge_rows, blocked_rows)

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
        return _blocked(event_id, relation_group, "multi_outcome_underround", row_blockers, rows=rows)
    if not all(row.get("basket_complete") is True for row in rows):
        return _blocked(event_id, relation_group, "multi_outcome_underround", ("constraint_not_exact",), rows=rows)
    expected_counts = {_positive_int(row.get("expected_outcome_count")) for row in rows}
    if len(expected_counts) != 1 or expected_counts == {None} or next(iter(expected_counts)) != len(rows):
        return _blocked(event_id, relation_group, "multi_outcome_underround", ("constraint_not_exact",), rows=rows)
    prices = [_unit(row.get("best_ask")) for row in rows]
    if any(price is None for price in prices):
        return _blocked(event_id, relation_group, "multi_outcome_underround", ("missing_executable_price",), rows=rows)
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
        "market_id": _text(rows[0].get("market_id")),
        "outcome_id": "constraint:multi_outcome_underround",
        "market_ids": [_text(row.get("market_id")) for row in rows],
        "best_bid": _unit(rows[0].get("best_bid")),
        "best_ask": _unit(rows[0].get("best_ask")),
        "depth_notional": _aggregate_depth(rows),
        "source_leg_count": len(rows),
        "expected_edge_after_costs_bps": round(edge_bps, 6),
        "price_source": "best_bid_ask_depth",
        "public_source_provenance": "polymarket_gamma_event",
        **_resolution_source_evidence(rows),
        **_fill_replay_evidence(rows),
        **_manipulation_risk_evidence(rows),
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def _evaluate_binary_complement(
    *,
    event_id: str,
    relation_group: str,
    rows: Sequence[Mapping[str, Any]],
    min_edge_bps: float,
) -> dict[str, Any] | None:
    if len(rows) != 2:
        return None
    if any(_number(row.get("threshold")) is not None for row in rows):
        return None
    if not _exact_binary_complement_rows(rows):
        return _blocked(event_id, relation_group, "binary_complement_underround", ("constraint_not_exact",), rows=rows)
    row_blockers = _row_blockers(rows)
    if row_blockers:
        return _blocked(event_id, relation_group, "binary_complement_underround", row_blockers, rows=rows)
    prices = [_unit(row.get("best_ask")) for row in rows]
    if any(price is None for price in prices):
        return _blocked(event_id, relation_group, "binary_complement_underround", ("missing_executable_price",), rows=rows)
    ask_sum = sum(price for price in prices if price is not None)
    edge_bps = max(0.0, (1.0 - ask_sum) * 10_000.0)
    if edge_bps < min_edge_bps:
        return _no_edge(event_id, relation_group, "binary_complement_underround", "true_no_constraint_violation_after_costs")
    return {
        "status": "candidate",
        "candidate_key": _candidate_key(event_id, relation_group, "binary_complement_underround"),
        "family": "constraint_violation",
        "constraint_type": "binary_complement_underround",
        "venue": "polymarket",
        "event_id": event_id,
        "relation_group": relation_group,
        "market_id": _text(rows[0].get("market_id")),
        "outcome_id": "constraint:binary_complement_underround",
        "market_ids": [_text(row.get("market_id")) for row in rows],
        "best_bid": _unit(rows[0].get("best_bid")),
        "best_ask": _unit(rows[0].get("best_ask")),
        "depth_notional": _aggregate_depth(rows),
        "source_leg_count": len(rows),
        "expected_edge_after_costs_bps": round(edge_bps, 6),
        "price_source": "best_bid_ask_depth",
        "public_source_provenance": "polymarket_gamma_event",
        **_resolution_source_evidence(rows),
        **_fill_replay_evidence(rows),
        **_manipulation_risk_evidence(rows),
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
        return _blocked(event_id, relation_group, "threshold_monotonicity_violation", row_blockers, rows=threshold_rows)
    threshold_rows = sorted(threshold_rows, key=lambda row: _number(row.get("threshold")) or 0.0)
    best: dict[str, Any] | None = None
    best_edge = 0.0
    for low, high in zip(threshold_rows, threshold_rows[1:]):
        low_bid = _unit(low.get("best_bid"))
        low_ask = _unit(low.get("best_ask"))
        high_bid = _unit(high.get("best_bid"))
        if low_bid is None or low_ask is None or high_bid is None:
            return _blocked(event_id, relation_group, "threshold_monotonicity_violation", ("missing_executable_price",), rows=(low, high))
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
                "market_id": _text(low.get("market_id")),
                "outcome_id": "constraint:threshold_monotonicity_violation",
                "best_bid": low_bid,
                "best_ask": low_ask,
                "depth_notional": _aggregate_depth((low, high)),
                "source_leg_count": 2,
                "long_market_id": _text(low.get("market_id")),
                "short_market_id": _text(high.get("market_id")),
                "low_threshold": _number(low.get("threshold")),
                "high_threshold": _number(high.get("threshold")),
                "expected_edge_after_costs_bps": round(edge_bps, 6),
                "price_source": "best_bid_ask_depth",
                "public_source_provenance": "polymarket_gamma_event",
                **_resolution_source_evidence((low, high)),
                **_fill_replay_evidence((low, high)),
                **_manipulation_risk_evidence((low, high)),
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
            }
    if best is None or best_edge < min_edge_bps:
        return _no_edge(event_id, relation_group, "threshold_monotonicity_violation", "true_no_constraint_violation_after_costs")
    return best


def _blocked(
    event_id: str,
    relation_group: str,
    constraint_type: str,
    blockers: Sequence[str],
    *,
    rows: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    blocker_list = [_text(blocker) for blocker in blockers if _text(blocker)]
    blocked = {
        "status": "blocked",
        "event_id": event_id,
        "relation_group": relation_group,
        "constraint_type": constraint_type,
        "blocker": blocker_list[0] if blocker_list else "unknown",
        "blockers": blocker_list or ["unknown"],
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }
    blocked.update(_blocked_row_source_diagnostics(rows))
    return blocked


def _blocked_row_source_diagnostics(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {}
    rules_source_status_counts = Counter(
        _text(row.get("rules_source_status")) or "unknown" for row in rows
    )
    public_source_provenance_values = sorted(
        {source for row in rows if (source := _text(row.get("public_source_provenance")))}
    )
    rules_text_available_count = sum(1 for row in rows if row.get("rules_text_available") is True)
    diagnostics: dict[str, Any] = {
        "source_row_count": len(rows),
        "rules_source_status_counts": _sorted_counts(rules_source_status_counts),
        "rules_text_available_count": rules_text_available_count,
    }
    if public_source_provenance_values:
        diagnostics["public_source_provenance_values"] = public_source_provenance_values[:5]
    return diagnostics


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


def _exact_binary_complement_rows(rows: Sequence[Mapping[str, Any]]) -> bool:
    if len(rows) != 2:
        return False
    market_ids = {_text(row.get("market_id")) for row in rows}
    if len(market_ids) != 1 or not next(iter(market_ids), ""):
        return False
    labels = {_normalized_binary_label(row.get("outcome_label") or row.get("outcome_id")) for row in rows}
    return labels in ({"up", "down"}, {"yes", "no"})


def _normalized_binary_label(raw: Any) -> str:
    label = _text(raw).casefold()
    normalized = " ".join(label.replace("_", " ").replace("-", " ").split())
    aliases = {
        "up": "up",
        "higher": "up",
        "yes": "yes",
        "down": "down",
        "lower": "down",
        "no": "no",
    }
    return aliases.get(normalized, normalized)


def _resolution_source_evidence(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    sources = tuple(dict.fromkeys(_text(row.get("rules_source")) for row in rows if _text(row.get("rules_source"))))
    if not sources:
        return {"resolution_risk_status": "blocked", "resolution_source_blocker": "missing_resolution_source"}
    generic = [source for source in sources if _generic_resolution_source(source)]
    if generic:
        return {
            "resolution_risk_status": "blocked",
            "resolution_source_blocker": "generic_resolution_source",
            "resolution_source_name": generic[0],
            "resolution_source_names": list(sources),
        }
    return {
        "resolution_risk_status": "clear",
        "resolution_source_name": sources[0],
        "resolution_source_names": list(sources),
    }


def _fill_replay_evidence(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    proof_rows: list[tuple[str, float, float]] = []
    for row in rows:
        if row.get("fill_replay_ready") is not True:
            return {"fill_replay_ready": False, "fill_replay_blocker": "missing_or_incomplete_fill_replay_evidence"}
        source = _text(row.get("fill_replay_source"))
        price = _unit(row.get("fill_replay_price"))
        notional = _positive(row.get("fill_replay_notional"))
        if not source or price is None or notional is None:
            return {"fill_replay_ready": False, "fill_replay_blocker": "missing_or_incomplete_fill_replay_evidence"}
        proof_rows.append((source, price, notional))
    sources = tuple(dict.fromkeys(source for source, _, _ in proof_rows))
    if not proof_rows or not sources:
        return {"fill_replay_ready": False, "fill_replay_blocker": "missing_or_incomplete_fill_replay_evidence"}
    return {
        "fill_replay_ready": True,
        "fill_replay_source": sources[0],
        "fill_replay_sources": list(sources),
        "fill_replay_leg_count": len(proof_rows),
        "fill_replay_price": round(sum(price for _, price, _ in proof_rows) / len(proof_rows), 10),
        "fill_replay_notional": round(sum(notional for _, _, notional in proof_rows), 6),
    }


def _manipulation_risk_evidence(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    proof_sources: list[str] = []
    for row in rows:
        status = _text(row.get("manipulation_risk_status"))
        if status in {"elevated", "high", "unknown", "blocked"}:
            return {
                "manipulation_risk_status": status,
                "manipulation_risk_blocker": "elevated_manipulation_risk",
            }
        source = _text(row.get("manipulation_risk_source"))
        if status not in {"clear", "low"} or not source or _generic_manipulation_risk_source(source):
            return {
                "manipulation_risk_status": "blocked",
                "manipulation_risk_blocker": "missing_or_incomplete_manipulation_risk_evidence",
            }
        if row.get("wash_trading_check_passed") is not True or row.get("thin_book_check_passed") is not True:
            return {
                "manipulation_risk_status": "blocked",
                "manipulation_risk_blocker": "missing_or_incomplete_manipulation_risk_evidence",
            }
        proof_sources.append(source)
    sources = tuple(dict.fromkeys(proof_sources))
    if not sources:
        return {
            "manipulation_risk_status": "blocked",
            "manipulation_risk_blocker": "missing_or_incomplete_manipulation_risk_evidence",
        }
    return {
        "manipulation_risk_status": "low",
        "manipulation_risk_source": sources[0],
        "manipulation_risk_sources": list(sources),
        "manipulation_risk_leg_count": len(proof_sources),
        "wash_trading_check_passed": True,
        "thin_book_check_passed": True,
    }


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


def _generic_resolution_source(source: str) -> bool:
    normalized = " ".join(source.casefold().replace("_", " ").split())
    generic_values = {
        "public",
        "public reporting",
        "public api",
        "official",
        "official source",
        "credible reporting",
        "polymarket gamma market rules",
        "polymarket gamma placeholder",
        "polymarket placeholder",
    }
    return normalized in generic_values


def _market_rules_source_evidence(market: Mapping[str, Any]) -> tuple[str, str, str, str]:
    for field_path, raw_source in _explicit_resolution_source_candidates(market):
        source = _text(raw_source)
        if not source:
            continue
        if _generic_resolution_source(source):
            return source, "generic_resolution_source", field_path, "generic_explicit_resolution_source"
        materialization = (
            "explicit_upstream_named_resolution_source"
            if field_path.startswith("events[") or field_path.startswith("event.")
            else "explicit_market_named_resolution_source"
        )
        return source, "named_resolution_source", field_path, materialization
    return "", "missing_named_resolution_source", "", "missing_explicit_resolution_source"


def _explicit_resolution_source_candidates(market: Mapping[str, Any]) -> tuple[tuple[str, Any], ...]:
    candidates: list[tuple[str, Any]] = [
        ("resolution_source", market.get("resolution_source")),
        ("resolutionSource", market.get("resolutionSource")),
        ("rules_source", market.get("rules_source")),
    ]
    event_payload = market.get("event")
    if isinstance(event_payload, Mapping):
        candidates.extend(
            [
                ("event.resolution_source", event_payload.get("resolution_source")),
                ("event.resolutionSource", event_payload.get("resolutionSource")),
                ("event.rules_source", event_payload.get("rules_source")),
            ]
        )
    events_payload = market.get("events")
    if isinstance(events_payload, Sequence) and not isinstance(events_payload, (str, bytes, bytearray)):
        for index, event in enumerate(events_payload):
            if not isinstance(event, Mapping):
                continue
            candidates.extend(
                [
                    (f"events[{index}].resolution_source", event.get("resolution_source")),
                    (f"events[{index}].resolutionSource", event.get("resolutionSource")),
                    (f"events[{index}].rules_source", event.get("rules_source")),
                ]
            )
    return tuple(candidates)


def _excerpt(text: str, limit: int = 240) -> str:
    normalized = " ".join(text.split())
    if len(normalized) <= limit:
        return normalized
    return normalized[: max(0, limit - 1)].rstrip() + "…"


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
        rules_source = _text(row.get("rules_source"))
        if not rules_source:
            blockers.append("missing_rules_provenance")
        elif _generic_resolution_source(rules_source):
            blockers.append("generic_rules_provenance")
        if _positive(row.get("depth_notional")) is None:
            blockers.append("thin_book_or_exit_liquidity_risk")
    seen: set[str] = set()
    unique: list[str] = []
    for blocker in blockers:
        if blocker not in seen:
            seen.add(blocker)
            unique.append(blocker)
    return tuple(unique)


def _aggregate_depth(rows: Sequence[Mapping[str, Any]]) -> float:
    return round(sum(_positive(row.get("depth_notional")) or 0.0 for row in rows), 6)


def _text_sequence(raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes, bytearray)):
        return ()
    values: list[str] = []
    for item in raw:
        value = _text(item)
        if value:
            values.append(value)
    return tuple(values)


def _best_ask_notional(book: Any, *, best_ask: float) -> float | None:
    if not isinstance(book, Mapping):
        return None
    asks = book.get("asks")
    if not isinstance(asks, Sequence) or isinstance(asks, (str, bytes, bytearray)):
        return None
    best_size: float | None = None
    for level in asks:
        if isinstance(level, Mapping):
            price = _unit(level.get("price", level.get("px")))
            size = _positive(level.get("size", level.get("sz", level.get("quantity"))))
        elif isinstance(level, Sequence) and not isinstance(level, (str, bytes, bytearray)):
            price = _unit(level[0] if len(level) >= 1 else None)
            size = _positive(level[1] if len(level) >= 2 else None)
        else:
            continue
        if price is None or size is None:
            continue
        if math.isclose(price, best_ask, rel_tol=0.0, abs_tol=1e-12):
            best_size = size
            break
    if best_size is None:
        return None
    return best_ask * best_size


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
