from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping

from src.ingest.hyperliquid_outcome_ingestor import HyperliquidOutcomeIngestReport, HyperliquidOutcomeRow

SCHEMA = "hyperliquid_probability_market_comparison_v1"
_REQUIRED_SOURCE_GUARDRAILS = {
    "advisory_only": True,
    "compare_only": True,
    "not_for_runtime_policy": True,
    "generates_signals": False,
    "all_mids_executable_evidence": False,
}


def build_hyperliquid_probability_comparison_artifact(
    probability_artifact: Mapping[str, object] | None,
    report: HyperliquidOutcomeIngestReport | None,
    *,
    uncertainty_margin_bps: object = 0.0,
) -> dict[str, object]:
    """Compare advisory forecast probabilities against executable Hyperliquid market prices.

    This is an operator/reporting diagnostic only. It consumes the existing
    probability artifact and existing observe report; it does not fetch data,
    generate signals, promote candidates, or affect runtime/live policy.
    """

    rows: list[dict[str, object]] = []
    unavailable_reason_counts: Counter[str] = Counter()
    available_count = 0
    positive_after_cost_count = 0
    margin_bps = _non_negative_bps(uncertainty_margin_bps)
    source_guardrails_ok = _source_guardrails_ok(probability_artifact)
    observe_rows = _observe_rows_by_asset_id(report)

    for probability_row in _probability_rows(probability_artifact):
        payload = _comparison_row(
            probability_row,
            observe_rows.get(_asset_id(probability_row)),
            source_guardrails_ok=source_guardrails_ok,
            uncertainty_margin_bps=margin_bps,
        )
        if payload["status"] == "available":
            available_count += 1
            if payload["positive_after_cost"] is True:
                positive_after_cost_count += 1
        else:
            for reason in payload["unavailable_reasons"]:
                unavailable_reason_counts[str(reason)] += 1
        rows.append(payload)

    unavailable_count = len(rows) - available_count
    return {
        "schema": SCHEMA,
        "version": 1,
        "venue": "hyperliquid",
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "generates_signals": False,
        "all_mids_executable_evidence": False,
        "source_schema": str((probability_artifact or {}).get("schema", "")) if isinstance(probability_artifact, Mapping) else "",
        "price_source": "best_bid_ask_depth",
        "uncertainty_margin_bps": margin_bps,
        "positive_after_cost_count": positive_after_cost_count,
        "row_count": len(rows),
        "available_count": available_count,
        "unavailable_count": unavailable_count,
        "unavailable_reason_counts": dict(sorted(unavailable_reason_counts.items())),
        "rows": rows,
    }


def _comparison_row(
    probability_row: Mapping[str, object],
    observe_row: HyperliquidOutcomeRow | None,
    *,
    source_guardrails_ok: bool,
    uncertainty_margin_bps: float,
) -> dict[str, object]:
    reasons: list[str] = []
    diagnostic = probability_row.get("probability_diagnostic")
    forecast_probability = _forecast_probability(diagnostic)
    if not source_guardrails_ok:
        reasons.append("source_guardrail_violation")
    if forecast_probability is None:
        reasons.extend(_probability_unavailable_reasons(diagnostic))
    book = observe_row.book if observe_row is not None else None
    if observe_row is None or not observe_row.executable_evidence or book is None or not book.is_two_sided:
        reasons.append("missing_executable_book_evidence")

    best_bid = book.best_bid if book is not None else None
    best_ask = book.best_ask if book is not None else None
    market_mid = book.mid_executable if book is not None else None
    if market_mid is not None and not _is_unit_probability(market_mid):
        reasons.append("invalid_market_mid_probability")

    available = not reasons
    buy_gap_bps = _edge_bps(forecast_probability, best_ask) if available else None
    sell_gap_bps = _edge_bps(best_bid, forecast_probability) if available else None
    positive_side, after_cost_edge_bps = _after_cost_edge(
        buy_gap_bps,
        sell_gap_bps,
        uncertainty_margin_bps=uncertainty_margin_bps,
    )
    return {
        "venue": str(probability_row.get("venue", "hyperliquid") or "hyperliquid"),
        "venue_market_id": str(probability_row.get("venue_market_id", "") or ""),
        "venue_token_id": str(probability_row.get("venue_token_id", "") or ""),
        "asset_id": _asset_id(probability_row),
        "normalized_event_id": str(probability_row.get("normalized_event_id", "") or ""),
        "side": str(probability_row.get("side", "") or ""),
        "status": "available" if available else "unavailable",
        "forecast_probability": _round_probability(forecast_probability) if available else None,
        "market_mid_probability": _round_probability(market_mid) if market_mid is not None else None,
        "best_bid": _round_probability(best_bid) if best_bid is not None else None,
        "best_ask": _round_probability(best_ask) if best_ask is not None else None,
        "forecast_minus_mid_bps": _edge_bps(forecast_probability, market_mid) if available else None,
        "buy_gap_bps": buy_gap_bps,
        "sell_gap_bps": sell_gap_bps,
        "uncertainty_margin_bps": uncertainty_margin_bps,
        "positive_after_cost": after_cost_edge_bps is not None and after_cost_edge_bps > 0.0,
        "positive_after_cost_side": positive_side,
        "after_cost_edge_bps": after_cost_edge_bps,
        "price_source": "best_bid_ask_depth",
        "unavailable_reasons": list(dict.fromkeys(reasons)),
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "generates_signals": False,
        "all_mids_executable_evidence": False,
    }


def _source_guardrails_ok(artifact: Mapping[str, object] | None) -> bool:
    if not isinstance(artifact, Mapping):
        return False
    if artifact.get("schema") != "hyperliquid_probability_artifact_v1":
        return False
    return all(artifact.get(key) is expected for key, expected in _REQUIRED_SOURCE_GUARDRAILS.items())


def _probability_rows(artifact: Mapping[str, object] | None) -> list[Mapping[str, object]]:
    if not isinstance(artifact, Mapping):
        return []
    raw_rows = artifact.get("rows", [])
    if not isinstance(raw_rows, list):
        return []
    return [row for row in raw_rows if isinstance(row, Mapping)]


def _observe_rows_by_asset_id(report: HyperliquidOutcomeIngestReport | None) -> dict[str, HyperliquidOutcomeRow]:
    rows: dict[str, HyperliquidOutcomeRow] = {}
    for row in list(report.rows if report is not None else []):
        asset_id = str(row.contract_key.asset_id or "").strip()
        if asset_id:
            rows[asset_id] = row
    return rows


def _asset_id(row: Mapping[str, object]) -> str:
    return str(row.get("asset_id", "") or "").strip()


def _forecast_probability(diagnostic: object) -> float | None:
    if not isinstance(diagnostic, Mapping):
        return None
    if diagnostic.get("status") != "available" or diagnostic.get("probability_available") is not True:
        return None
    value = _finite_float(diagnostic.get("forecast_probability"))
    return value if _is_unit_probability(value) else None


def _probability_unavailable_reasons(diagnostic: object) -> list[str]:
    if not isinstance(diagnostic, Mapping):
        return ["missing_probability"]
    raw_reasons = diagnostic.get("unavailable_reasons", [])
    reasons = [str(reason) for reason in raw_reasons if str(reason)] if isinstance(raw_reasons, list) else []
    return reasons or ["missing_probability"]


def _finite_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _is_unit_probability(value: float | None) -> bool:
    return value is not None and 0.0 <= value <= 1.0


def _non_negative_bps(value: object) -> float:
    number = _finite_float(value)
    if number is None or number < 0.0:
        return 0.0
    return round(number, 6)


def _round_probability(value: float | None) -> float | None:
    return round(value, 8) if value is not None else None


def _edge_bps(left: float | None, right: float | None) -> float | None:
    if left is None or right is None:
        return None
    return round((left - right) * 10_000.0, 6)


def _after_cost_edge(
    buy_gap_bps: float | None,
    sell_gap_bps: float | None,
    *,
    uncertainty_margin_bps: float,
) -> tuple[str, float | None]:
    candidates = [("buy", buy_gap_bps), ("sell", sell_gap_bps)]
    finite_candidates = [(side, gap) for side, gap in candidates if gap is not None]
    if not finite_candidates:
        return "", None
    side, gross_gap = max(finite_candidates, key=lambda item: item[1])
    return side, round(gross_gap - uncertainty_margin_bps, 6)
