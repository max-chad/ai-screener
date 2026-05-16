from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any


_REPROBE_ARTIFACT_VERSION = 1


def _strict_text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _finite_float(value: Any) -> float | None:
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _levels(payload: Any) -> list[Mapping[str, Any]]:
    return [row for row in payload if isinstance(row, Mapping)] if isinstance(payload, list) else []


def _best_bid(book: Mapping[str, Any]) -> tuple[float | None, float | None]:
    best_price: float | None = None
    best_size: float | None = None
    for level in _levels(book.get("bids")):
        price = _finite_float(level.get("price"))
        size = _finite_float(level.get("size"))
        if price is None or size is None or size <= 0:
            continue
        if best_price is None or price > best_price:
            best_price = price
            best_size = size
    return best_price, best_size


def _best_ask(book: Mapping[str, Any]) -> tuple[float | None, float | None]:
    best_price: float | None = None
    best_size: float | None = None
    for level in _levels(book.get("asks")):
        price = _finite_float(level.get("price"))
        size = _finite_float(level.get("size"))
        if price is None or size is None or size <= 0:
            continue
        if best_price is None or price < best_price:
            best_price = price
            best_size = size
    return best_price, best_size


def _timestamp_ms(book: Mapping[str, Any]) -> int | None:
    for key in ("timestamp_ms", "snapshot_ts_ms", "observed_ts_ms"):
        raw = book.get(key)
        if isinstance(raw, bool) or raw is None:
            continue
        try:
            parsed = int(raw)
        except (TypeError, ValueError):
            continue
        return parsed if parsed > 0 else None
    return None


def _rounded(value: float | None) -> float | None:
    return round(value, 6) if value is not None else None


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _positive_float(value: Any) -> float | None:
    parsed = _finite_float(value)
    return parsed if parsed is not None and parsed > 0 else None


def _nonnegative_float(value: Any) -> float | None:
    parsed = _finite_float(value)
    return parsed if parsed is not None and parsed >= 0 else None


def _side_depth_notional(book: Mapping[str, Any] | None, trade_side: str) -> float | None:
    if book is None:
        return None
    levels = _levels(book.get("asks")) if trade_side == "buy" else _levels(book.get("bids")) if trade_side == "sell" else []
    total = 0.0
    for level in levels:
        price = _positive_float(level.get("price"))
        size = _positive_float(level.get("size"))
        if price is None or size is None:
            continue
        total += price * size
    return total if total > 0 else None


def _fill_realism_diagnostics(
    candidate: Mapping[str, Any],
    *,
    book: Mapping[str, Any] | None,
    trade_side: str,
    spread_bps: float | None,
) -> dict[str, Any]:
    requested_notional = _positive_float(candidate.get("requested_notional"))
    capacity_depth_notional = _side_depth_notional(book, trade_side)
    max_spread_bps = _nonnegative_float(candidate.get("max_spread_bps")) or 500.0
    max_depth_utilization = _positive_float(candidate.get("max_depth_utilization")) or 0.45
    blockers: list[str] = []
    if requested_notional is None:
        blockers.append("missing_requested_notional")
    if capacity_depth_notional is None:
        blockers.append("missing_capacity_depth_notional")
    if spread_bps is None:
        blockers.append("missing_spread_bps")
    executable_notional = (
        min(requested_notional, capacity_depth_notional)
        if requested_notional is not None and capacity_depth_notional is not None
        else None
    )
    fill_ratio = executable_notional / requested_notional if executable_notional is not None and requested_notional else None
    depth_utilization = requested_notional / capacity_depth_notional if requested_notional and capacity_depth_notional else None
    if spread_bps is not None and spread_bps > max_spread_bps:
        blockers.append("wide_spread")
    if requested_notional is not None and capacity_depth_notional is not None and capacity_depth_notional < requested_notional:
        blockers.append("thin_book")
    if depth_utilization is not None and depth_utilization > max_depth_utilization:
        blockers.append("high_depth_utilization")
    missing_blockers = {
        "missing_requested_notional",
        "missing_capacity_depth_notional",
        "missing_spread_bps",
    }
    if any(blocker in missing_blockers for blocker in blockers):
        label = "missing_fill_capacity_inputs"
    elif blockers:
        label = "capacity_constrained"
    else:
        label = "capacity_supported"
    return {
        "requested_notional": _rounded(requested_notional),
        "executable_notional": _rounded(executable_notional),
        "capacity_depth_notional": _rounded(capacity_depth_notional),
        "fill_ratio": _rounded(fill_ratio),
        "depth_utilization": _rounded(depth_utilization),
        "max_spread_bps": _rounded(max_spread_bps),
        "max_depth_utilization": _rounded(max_depth_utilization),
        "fill_realism_label": label,
        "fill_realism_blockers": blockers,
        "fill_realism_advisory_only": True,
        "fill_realism_not_for_runtime_policy": True,
    }


def _fair_value_probability(candidate: Mapping[str, Any]) -> float | None:
    value = _finite_float(candidate.get("fair_value_probability"))
    return value if value is not None and 0.0 < value < 1.0 else None


def _fair_value_repair_label(reason: str) -> str | None:
    if reason == "no_accepted_forecast_scorecard_segments":
        return "run_market_baseline_calibration_shadow_experiment_offline"
    if reason == "no_forecast_scorecard_segments":
        return "collect_forecast_scorecard_history"
    if reason == "no_historical_forecast_samples":
        return "collect_historical_forecast_samples"
    if reason == "insufficient_forecast_training_samples":
        return "increase_forecast_training_samples"
    return None


def _fair_value_provenance(candidate: Mapping[str, Any]) -> dict[str, Any]:
    probability = _fair_value_probability(candidate)
    source = _strict_text(candidate.get("fair_value_probability_source"))
    unavailable_reason = _strict_text(candidate.get("fair_value_probability_unavailable_reason"))
    repair_label = _strict_text(candidate.get("fair_value_probability_repair_label")) or _fair_value_repair_label(
        unavailable_reason
    )
    ready = (
        probability is not None
        and source != ""
        and candidate.get("fair_value_probability_available") is True
        and candidate.get("fair_value_probability_advisory_only") is True
        and candidate.get("fair_value_probability_compare_only") is True
        and candidate.get("fair_value_probability_not_for_runtime_policy") is True
    )
    return {
        "fair_value_probability_source": source or None,
        "fair_value_probability_version": _strict_text(candidate.get("fair_value_probability_version")) or None,
        "fair_value_probability_horizon": _strict_text(candidate.get("fair_value_probability_horizon")) or None,
        "fair_value_probability_samples": _finite_float(candidate.get("fair_value_probability_samples")),
        "fair_value_probability_unavailable_reason": unavailable_reason or None,
        "fair_value_probability_repair_label": repair_label,
        "fair_value_probability_available": candidate.get("fair_value_probability_available") is True,
        "fair_value_probability_advisory_only": candidate.get("fair_value_probability_advisory_only") is True,
        "fair_value_probability_compare_only": candidate.get("fair_value_probability_compare_only") is True,
        "fair_value_probability_not_for_runtime_policy": candidate.get("fair_value_probability_not_for_runtime_policy") is True,
        "fair_value_probability_provenance_ready": ready,
    }


def _diagnostics(
    candidate: Mapping[str, Any],
    *,
    best_bid: float | None,
    best_bid_size: float | None,
    best_ask: float | None,
    best_ask_size: float | None,
    spread_bps: float | None,
    fresh_quote_ready: bool,
) -> dict[str, Any]:
    trade_side = _strict_text(candidate.get("trade_side")).lower()
    diagnostic_blockers: list[str] = []
    executable_price: float | None = None
    executable_size: float | None = None
    if not fresh_quote_ready:
        diagnostic_blockers.append("fresh_quote_not_ready")
    elif trade_side == "buy":
        executable_price = best_ask
        executable_size = best_ask_size
    elif trade_side == "sell":
        executable_price = best_bid
        executable_size = best_bid_size
    else:
        diagnostic_blockers.append("unsupported_trade_side")

    capacity_notional = (
        executable_price * executable_size
        if executable_price is not None and executable_size is not None and executable_price > 0 and executable_size > 0
        else None
    )
    fair_value = _fair_value_probability(candidate)
    fair_value_provenance = _fair_value_provenance(candidate)
    taker_fee_bps = _finite_float(candidate.get("taker_fee_bps"))
    slippage_bps = _finite_float(candidate.get("slippage_bps"))
    adverse_selection_bps = _finite_float(candidate.get("adverse_selection_bps"))
    spread_cost_bps = spread_bps / 2.0 if spread_bps is not None and spread_bps >= 0 else None
    trusted_fair_value = fair_value if fair_value_provenance["fair_value_probability_provenance_ready"] else None
    valid_taker_fee_bps = taker_fee_bps if taker_fee_bps is not None and taker_fee_bps >= 0 else None
    valid_slippage_bps = slippage_bps if slippage_bps is not None and slippage_bps >= 0 else None
    valid_adverse_selection_bps = (
        adverse_selection_bps if adverse_selection_bps is not None and adverse_selection_bps >= 0 else None
    )
    if trusted_fair_value is None:
        diagnostic_blockers.append("missing_fair_value_probability")
    if valid_taker_fee_bps is None:
        diagnostic_blockers.append("missing_taker_fee_bps")
    if valid_slippage_bps is None:
        diagnostic_blockers.append("missing_slippage_bps")
    if valid_adverse_selection_bps is None:
        diagnostic_blockers.append("missing_adverse_selection_bps")
    if capacity_notional is None:
        diagnostic_blockers.append("missing_top_of_book_capacity")

    gross_edge_bps: float | None = None
    if executable_price is not None and executable_price > 0 and trusted_fair_value is not None:
        if trade_side == "buy":
            gross_edge_bps = ((trusted_fair_value - executable_price) / executable_price) * 10_000
        elif trade_side == "sell":
            gross_edge_bps = ((executable_price - trusted_fair_value) / executable_price) * 10_000

    total_probability_cost_bps: float | None = None
    if (
        valid_taker_fee_bps is not None
        and valid_slippage_bps is not None
        and valid_adverse_selection_bps is not None
        and spread_cost_bps is not None
    ):
        total_probability_cost_bps = valid_taker_fee_bps + valid_slippage_bps + valid_adverse_selection_bps + spread_cost_bps
    break_even_probability: float | None = None
    probability_margin_bps: float | None = None
    net_ev_per_share: float | None = None
    if executable_price is not None and total_probability_cost_bps is not None and trusted_fair_value is not None:
        cost_probability = executable_price * (total_probability_cost_bps / 10_000.0)
        if trade_side == "buy":
            break_even_probability = executable_price + cost_probability
            probability_margin_bps = (trusted_fair_value - break_even_probability) * 10_000.0
        elif trade_side == "sell":
            break_even_probability = executable_price - cost_probability
            probability_margin_bps = (break_even_probability - trusted_fair_value) * 10_000.0
        if probability_margin_bps is not None:
            net_ev_per_share = probability_margin_bps / 10_000.0
    net_edge_bps = (
        gross_edge_bps - total_probability_cost_bps
        if gross_edge_bps is not None and total_probability_cost_bps is not None
        else None
    )

    return {
        "fair_value_probability": _rounded(fair_value),
        **fair_value_provenance,
        "taker_fee_bps": _rounded(taker_fee_bps) if taker_fee_bps is not None and taker_fee_bps >= 0 else None,
        "slippage_bps": _rounded(slippage_bps) if slippage_bps is not None and slippage_bps >= 0 else None,
        "adverse_selection_bps": _rounded(adverse_selection_bps)
        if adverse_selection_bps is not None and adverse_selection_bps >= 0
        else None,
        "spread_cost_bps": _rounded(spread_cost_bps),
        "total_probability_cost_bps": _rounded(total_probability_cost_bps),
        "break_even_probability": _rounded(break_even_probability),
        "probability_margin_bps": _rounded(probability_margin_bps),
        "net_ev_per_share": _rounded(net_ev_per_share),
        "executable_price": _rounded(executable_price),
        "executable_size": _rounded(executable_size),
        "top_of_book_capacity_notional": _rounded(capacity_notional),
        "fill_capacity_ready": capacity_notional is not None,
        "gross_edge_bps": _rounded(gross_edge_bps),
        "net_after_cost_edge_bps": _rounded(net_edge_bps),
        "after_cost_edge_available": net_edge_bps is not None and not diagnostic_blockers,
        "after_cost_edge_positive": net_edge_bps is not None and not diagnostic_blockers and net_edge_bps > 0,
        "diagnostic_blockers": diagnostic_blockers,
    }


def _reprobe_row(
    candidate: Mapping[str, Any],
    *,
    quote_books: Mapping[str, Mapping[str, Any]],
    observed_ts_ms: int,
    max_quote_age_ms: int,
) -> dict[str, Any]:
    candidate_key = _strict_text(candidate.get("candidate_key"))
    market_id = _strict_text(candidate.get("market_id"))
    token_id = _strict_text(candidate.get("token_id"))
    blockers: list[str] = []
    if not candidate_key or not market_id or not token_id:
        blockers.append("invalid_identity")
    book = quote_books.get(token_id) if token_id and "invalid_identity" not in blockers else None
    if "invalid_identity" in blockers:
        best_bid = best_bid_size = best_ask = best_ask_size = None
        quote_age_ms = None
    elif book is None:
        blockers.append("missing_fresh_book")
        best_bid = best_bid_size = best_ask = best_ask_size = None
        quote_age_ms = None
    else:
        best_bid, best_bid_size = _best_bid(book)
        best_ask, best_ask_size = _best_ask(book)
        ts_ms = _timestamp_ms(book)
        quote_age_ms = observed_ts_ms - ts_ms if ts_ms is not None else None
        if quote_age_ms is None or quote_age_ms < 0 or quote_age_ms > max_quote_age_ms:
            blockers.append("stale_quote_book")
        if best_bid is None or best_ask is None or best_bid <= 0 or best_ask <= 0 or best_ask < best_bid:
            blockers.append("missing_executable_bid_ask")
    mid_price = (best_bid + best_ask) / 2 if best_bid is not None and best_ask is not None else None
    spread_bps = ((best_ask - best_bid) / mid_price) * 10_000 if mid_price and best_ask is not None and best_bid is not None else None
    fresh_quote_ready = not blockers
    return {
        "candidate_key": candidate_key,
        "family": _strict_text(candidate.get("family")),
        "market_id": market_id,
        "token_id": token_id,
        "trade_side": _strict_text(candidate.get("trade_side")),
        "source_type": _strict_text(candidate.get("source_type")),
        "adjusted_validation_score": _rounded(_finite_float(candidate.get("adjusted_validation_score"))),
        "best_bid": _rounded(best_bid),
        "best_bid_size": _rounded(best_bid_size),
        "best_ask": _rounded(best_ask),
        "best_ask_size": _rounded(best_ask_size),
        "mid_price": _rounded(mid_price),
        "spread_bps": _rounded(spread_bps),
        "quote_age_ms": quote_age_ms,
        "fresh_quote_ready": fresh_quote_ready,
        "blockers": blockers,
        **_fill_realism_diagnostics(
            candidate,
            book=book,
            trade_side=_strict_text(candidate.get("trade_side")).lower(),
            spread_bps=spread_bps,
        ),
        **_diagnostics(
            candidate,
            best_bid=best_bid,
            best_bid_size=best_bid_size,
            best_ask=best_ask,
            best_ask_size=best_ask_size,
            spread_bps=spread_bps,
            fresh_quote_ready=fresh_quote_ready,
        ),
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def _segment_rollups(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if not row.get("after_cost_edge_available"):
            continue
        family = _strict_text(row.get("family")) or "unknown"
        trade_side = _strict_text(row.get("trade_side")).lower() or "unknown"
        grouped.setdefault(f"{family}|{trade_side}", []).append(row)
    rollups: dict[str, dict[str, Any]] = {}
    for key, group_rows in grouped.items():
        probability_margins = [
            float(row["probability_margin_bps"])
            for row in group_rows
            if isinstance(row.get("probability_margin_bps"), int | float)
        ]
        total_costs = [
            float(row["total_probability_cost_bps"])
            for row in group_rows
            if isinstance(row.get("total_probability_cost_bps"), int | float)
        ]
        rollups[key] = {
            "candidate_count": len(group_rows),
            "positive_after_cost_edge_count": sum(1 for row in group_rows if row.get("after_cost_edge_positive") is True),
            "mean_probability_margin_bps": _rounded(_mean(probability_margins)),
            "mean_total_probability_cost_bps": _rounded(_mean(total_costs)),
        }
    return {key: rollups[key] for key in sorted(rollups)}


def build_broad_same_venue_reprobe_artifact(
    *,
    cycle_id: int,
    candidates: Sequence[Mapping[str, Any]],
    quote_books: Mapping[str, Mapping[str, Any]],
    observed_ts_ms: int,
    max_quote_age_ms: int = 30_000,
) -> dict[str, Any]:
    rows = [
        _reprobe_row(
            candidate,
            quote_books=quote_books,
            observed_ts_ms=observed_ts_ms,
            max_quote_age_ms=max_quote_age_ms,
        )
        for candidate in candidates
        if isinstance(candidate, Mapping)
    ]
    blocker_counts: dict[str, int] = {}
    fill_realism_label_counts: dict[str, int] = {}
    fill_realism_blocker_counts: dict[str, int] = {}
    for row in rows:
        for blocker in row["blockers"]:
            blocker_counts[blocker] = blocker_counts.get(blocker, 0) + 1
        label = _strict_text(row.get("fill_realism_label")) or "missing_fill_capacity_inputs"
        fill_realism_label_counts[label] = fill_realism_label_counts.get(label, 0) + 1
        for blocker in row.get("fill_realism_blockers", []):
            if isinstance(blocker, str):
                fill_realism_blocker_counts[blocker] = fill_realism_blocker_counts.get(blocker, 0) + 1
    fresh_rows = [row for row in rows if row["fresh_quote_ready"]]
    fill_capacity_rows = [row for row in rows if row["fill_capacity_ready"]]
    fair_value_rows = [row for row in rows if row["fair_value_probability_provenance_ready"]]
    after_cost_rows = [row for row in rows if row["after_cost_edge_available"]]
    positive_after_cost_rows = [row for row in rows if row["after_cost_edge_positive"]]
    total_capacity = sum(row["top_of_book_capacity_notional"] for row in fill_capacity_rows)
    fair_value_unavailable_reason_counts: dict[str, int] = {}
    fair_value_repair_label_counts: dict[str, int] = {}
    for row in rows:
        if row["fair_value_probability_provenance_ready"]:
            continue
        unavailable_reason = _strict_text(row.get("fair_value_probability_unavailable_reason")) or "missing"
        repair_label = _strict_text(row.get("fair_value_probability_repair_label")) or "missing"
        fair_value_unavailable_reason_counts[unavailable_reason] = (
            fair_value_unavailable_reason_counts.get(unavailable_reason, 0) + 1
        )
        fair_value_repair_label_counts[repair_label] = fair_value_repair_label_counts.get(repair_label, 0) + 1
    return {
        "version": _REPROBE_ARTIFACT_VERSION,
        "cycle_id": cycle_id,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_changed": False,
        "candidate_count": len(rows),
        "fresh_quote_candidate_count": len(fresh_rows),
        "blocked_candidate_count": len(rows) - len(fresh_rows),
        "fill_capacity_ready_count": len(fill_capacity_rows),
        "fair_value_available_count": len(fair_value_rows),
        "after_cost_edge_available_count": len(after_cost_rows),
        "positive_after_cost_edge_count": len(positive_after_cost_rows),
        "capacity_supported_count": fill_realism_label_counts.get("capacity_supported", 0),
        "capacity_constrained_count": fill_realism_label_counts.get("capacity_constrained", 0),
        "missing_fill_capacity_inputs_count": fill_realism_label_counts.get("missing_fill_capacity_inputs", 0),
        "fill_realism_label_counts": {key: fill_realism_label_counts[key] for key in sorted(fill_realism_label_counts)},
        "fill_realism_blocker_counts": {
            key: fill_realism_blocker_counts[key] for key in sorted(fill_realism_blocker_counts)
        },
        "total_top_of_book_capacity_notional": _rounded(total_capacity),
        "fair_value_unavailable_reason_counts": {
            reason: fair_value_unavailable_reason_counts[reason]
            for reason in sorted(fair_value_unavailable_reason_counts)
        },
        "fair_value_repair_label_counts": {
            label: fair_value_repair_label_counts[label] for label in sorted(fair_value_repair_label_counts)
        },
        "after_cost_segment_rollups": _segment_rollups(rows),
        "blocker_counts": {key: blocker_counts[key] for key in sorted(blocker_counts)},
        "rows": rows,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }
