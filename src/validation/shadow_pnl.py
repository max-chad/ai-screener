from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
import json
import math
from typing import AbstractSet
from urllib.parse import quote

from src.storage import DecisionJournalEntry


DEFAULT_SHADOW_DECISIONS = frozenset({"promote", "monitor"})
SHADOW_MARKOUT_HORIZONS_SECONDS: dict[str, float] = {
    "5m": 300.0,
    "15m": 900.0,
    "30m": 1_800.0,
    "1h": 3_600.0,
    "2h": 7_200.0,
    "4h": 14_400.0,
    "24h": 86_400.0,
}
_MARKOUT_FIELD_BY_HORIZON = {
    "5m": "markout_5m_bps",
    "15m": "markout_15m_bps",
    "30m": "markout_30m_bps",
    "1h": "markout_1h_bps",
    "2h": "markout_2h_bps",
    "4h": "markout_4h_bps",
    "24h": "markout_24h_bps",
}
_INVALID_IDENTIFIER_TEXTS = frozenset({"nan", "none", "null", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"})


@dataclass(frozen=True, slots=True)
class ShadowPriceObservation:
    market_id: str
    token_id: str
    observed_ts: float
    price: float
    source: str = ""


@dataclass(frozen=True, slots=True)
class ShadowTradeInput:
    cycle_id: int
    candidate_key: str
    hypothesis_id: str
    market_id: str
    token_id: str
    family: str
    trade_side: str
    decision: str
    validation_score: float
    adjusted_score: float
    reference_price: float
    requested_notional: float
    schema_version: int = 2
    case_id: str = ""
    run_id: str = ""
    event_type: str = "decision_logged"
    event_version: int = 1
    observation_version: int = 1
    market_title: str = ""
    question: str = ""
    rules: str = ""
    outcome: str = ""
    outcome_names: str = ""
    event_title: str = ""
    condition_id: str = ""
    market_url: str = ""
    market_category: str = ""
    market_category_source: str = "missing"
    market_tags: str = ""
    best_bid: float = 0.0
    best_ask: float = 0.0
    mid_price: float = 0.0
    spread_bps: float = 0.0
    bid_depth_notional: float = 0.0
    ask_depth_notional: float = 0.0
    book_depth_notional: float = 0.0
    book_ts: str = ""
    bid_book_levels: str = ""
    ask_book_levels: str = ""
    forecast_probability: float = 0.0
    model_probability: float = 0.0
    predicted_probability: float = 0.0
    hybrid_probability: float = 0.0
    market_prior: float = 0.0
    forecast_model_version: str = ""
    forecast_gate_reason: str = ""
    forecast_accepted: bool = False
    ev: float = 0.0
    edge_bps: float = 0.0
    fees_bps: float = 0.0
    slippage_bps: float = 0.0
    capacity_notional: float = 0.0
    structural_pair_id: str = ""
    structural_pair_executable_edge_bps: float = 0.0
    structural_pair_recommended_notional: float = 0.0
    structural_leg_fill_assumptions: str = ""
    entry_ts: float = 0.0


@dataclass(frozen=True, slots=True)
class ShadowTradeObservation:
    cycle_id: int
    candidate_key: str
    market_id: str
    token_id: str
    family: str
    trade_side: str
    observation_status: str
    entry_price: float | None
    simulated_fill_price: float | None
    requested_notional: float
    executable_notional: float
    fee_notional: float
    spread_slippage_bps: float
    executable_edge_bps: float
    net_entry_edge_bps: float
    blocked_reasons: tuple[str, ...]
    schema_version: int = 2
    case_id: str = ""
    run_id: str = ""
    event_type: str = "shadow_observation_snapshot"
    event_version: int = 1
    observation_version: int = 1
    market_title: str = ""
    question: str = ""
    rules: str = ""
    outcome: str = ""
    outcome_names: str = ""
    event_title: str = ""
    condition_id: str = ""
    market_url: str = ""
    market_category: str = ""
    market_category_source: str = "missing"
    market_tags: str = ""
    best_bid: float = 0.0
    best_ask: float = 0.0
    mid_price: float = 0.0
    spread_bps: float = 0.0
    bid_depth_notional: float = 0.0
    ask_depth_notional: float = 0.0
    book_depth_notional: float = 0.0
    book_ts: str = ""
    bid_book_levels: str = ""
    ask_book_levels: str = ""
    forecast_probability: float = 0.0
    model_probability: float = 0.0
    predicted_probability: float = 0.0
    hybrid_probability: float = 0.0
    market_prior: float = 0.0
    forecast_model_version: str = ""
    forecast_gate_reason: str = ""
    forecast_accepted: bool = False
    ev: float = 0.0
    edge_bps: float = 0.0
    fees_bps: float = 0.0
    slippage_bps: float = 0.0
    capacity_notional: float = 0.0
    entry_ts: float = 0.0
    markout_5m_bps: float | None = None
    markout_15m_bps: float | None = None
    markout_30m_bps: float | None = None
    markout_1h_bps: float | None = None
    markout_2h_bps: float | None = None
    markout_4h_bps: float | None = None
    markout_24h_bps: float | None = None
    markout_status_by_horizon: Mapping[str, str] | tuple[tuple[str, str], ...] = ()
    resolution_status: str = ""
    resolution_price: float | None = None
    resolved_win_loss: str = ""
    gross_resolution_pnl: float | None = None
    net_resolution_pnl: float | None = None
    outcome_source: str = ""
    outcome_checked_ts: float = 0.0


def _text(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _identifier(value: object) -> str:
    text = _text(value)
    if text.lower() in _INVALID_IDENTIFIER_TEXTS:
        return ""
    return text


def _normalized_trade_side(value: object) -> str:
    return _text(value).lower()


def _finite_float(value: object, *, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _safe_int(value: object) -> int:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return 0


def _non_negative_float(value: object, *, default: float = 0.0) -> float:
    number = _finite_float(value, default=default)
    return number if number >= 0.0 else 0.0


def _positive_float(value: object) -> float:
    number = _finite_float(value)
    return number if number > 0.0 else 0.0


def _valid_reference_price(value: object) -> float | None:
    number = _finite_float(value)
    if number <= 0.0:
        return None
    return number


def _valid_markout_price(value: object) -> float | None:
    number = _finite_float(value, default=math.nan)
    if not math.isfinite(number) or number < 0.0 or number > 1.0:
        return None
    return number


def _safe_positive_int(value: object, *, default: int = 1) -> int:
    parsed = _safe_int(value)
    return parsed if parsed > 0 else default


def _case_id_from_row(row: ShadowTradeInput) -> str:
    explicit = _identifier(row.case_id)
    if explicit:
        return explicit
    parts = (
        ("cycle_id", str(_safe_int(row.cycle_id))),
        ("candidate_key", _text(row.candidate_key)),
        ("market_id", _identifier(row.market_id)),
        ("token_id", _identifier(row.token_id)),
        ("trade_side", _normalized_trade_side(row.trade_side)),
    )
    return "case-v1|" + "|".join(f"{name}={quote(value, safe='')}" for name, value in parts)


def _observation_context_kwargs(row: ShadowTradeInput) -> dict[str, object]:
    return {
        "schema_version": _safe_positive_int(row.schema_version, default=2),
        "case_id": _case_id_from_row(row),
        "run_id": _text(row.run_id),
        "event_type": "shadow_observation_snapshot",
        "event_version": _safe_positive_int(row.event_version, default=1),
        "observation_version": _safe_positive_int(row.observation_version, default=1),
        "market_title": _text(row.market_title),
        "question": _text(row.question),
        "rules": _text(row.rules),
        "outcome": _text(row.outcome),
        "outcome_names": _text(row.outcome_names),
        "event_title": _text(row.event_title),
        "condition_id": _text(row.condition_id),
        "market_url": _text(row.market_url),
        "market_category": _text(row.market_category),
        "market_category_source": _text(row.market_category_source) or "missing",
        "market_tags": _text(row.market_tags),
        "best_bid": _finite_float(row.best_bid),
        "best_ask": _finite_float(row.best_ask),
        "mid_price": _finite_float(row.mid_price),
        "spread_bps": _finite_float(row.spread_bps),
        "bid_depth_notional": _non_negative_float(row.bid_depth_notional),
        "ask_depth_notional": _non_negative_float(row.ask_depth_notional),
        "book_depth_notional": _non_negative_float(row.book_depth_notional),
        "book_ts": _text(row.book_ts),
        "bid_book_levels": _text(row.bid_book_levels),
        "ask_book_levels": _text(row.ask_book_levels),
        "forecast_probability": _finite_float(row.forecast_probability),
        "model_probability": _finite_float(row.model_probability),
        "predicted_probability": _finite_float(row.predicted_probability),
        "hybrid_probability": _finite_float(row.hybrid_probability),
        "market_prior": _finite_float(row.market_prior),
        "forecast_model_version": _text(row.forecast_model_version),
        "forecast_gate_reason": _text(row.forecast_gate_reason),
        "forecast_accepted": bool(row.forecast_accepted),
        "ev": _finite_float(row.ev),
        "edge_bps": _finite_float(row.edge_bps),
        "fees_bps": _finite_float(row.fees_bps),
        "slippage_bps": _finite_float(row.slippage_bps),
        "capacity_notional": _non_negative_float(row.capacity_notional),
    }


def build_shadow_candidate_key(
    *,
    family: str,
    market_id: str,
    token_id: str,
    trade_side: str,
    hypothesis_id: str,
) -> str:
    parts = (
        ("family", _text(family)),
        ("market_id", _identifier(market_id)),
        ("token_id", _identifier(token_id)),
        ("trade_side", _normalized_trade_side(trade_side)),
        ("hypothesis_id", _text(hypothesis_id)),
    )
    return "v1|" + "|".join(f"{name}={quote(value, safe='')}" for name, value in parts)


def _executable_entry_price(*, trade_side: str, reference_price: float, best_bid: float, best_ask: float) -> float:
    if trade_side == "buy" and best_ask > 0.0:
        return best_ask
    if trade_side == "sell" and best_bid > 0.0:
        return best_bid
    return reference_price


def _book_levels_from_text(value: object) -> tuple[tuple[float, float], ...]:
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return ()
        try:
            raw = json.loads(text)
        except json.JSONDecodeError:
            return ()
    elif isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        raw = value
    else:
        return ()

    levels: list[tuple[float, float]] = []
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes, bytearray)):
        return ()
    for item in raw:
        if not isinstance(item, Sequence) or isinstance(item, (str, bytes, bytearray)) or len(item) < 2:
            return ()
        price = _positive_float(item[0])
        size = _positive_float(item[1])
        if price <= 0.0 or size <= 0.0:
            return ()
        levels.append((price, size))
    return tuple(levels)


def _book_levels_for_trade_side(row: ShadowTradeInput, *, trade_side: str) -> tuple[tuple[float, float], ...]:
    if trade_side == "buy":
        return _book_levels_from_text(row.ask_book_levels)
    if trade_side == "sell":
        return _book_levels_from_text(row.bid_book_levels)
    return ()


def _walk_orderbook_notional(
    *,
    levels: tuple[tuple[float, float], ...],
    target_notional: float,
) -> tuple[float | None, float, float]:
    remaining = max(0.0, target_notional)
    spent_or_received = 0.0
    quantity = 0.0
    for price, size in levels:
        level_notional = price * size
        take_notional = min(remaining, level_notional)
        if take_notional <= 0.0:
            continue
        quantity += take_notional / price
        spent_or_received += take_notional
        remaining -= take_notional
        if remaining <= 1e-9:
            break
    if quantity <= 0.0:
        return None, 0.0, max(0.0, target_notional)
    return round(spent_or_received / quantity, 6), round(spent_or_received, 6), round(max(0.0, remaining), 6)


def _entry_execution_bps(*, trade_side: str, reference_price: float, fill_price: float) -> float:
    if reference_price <= 0.0 or fill_price <= 0.0:
        return 0.0
    if trade_side == "buy":
        return max(0.0, (fill_price - reference_price) / reference_price * 10_000.0)
    if trade_side == "sell":
        return max(0.0, (reference_price - fill_price) / reference_price * 10_000.0)
    return 0.0


def _side_depth_notional(row: ShadowTradeInput, *, trade_side: str) -> float:
    if trade_side == "buy":
        return _non_negative_float(row.ask_depth_notional)
    if trade_side == "sell":
        return _non_negative_float(row.bid_depth_notional)
    return 0.0


def _executable_notional(row: ShadowTradeInput, *, trade_side: str, requested_notional: float) -> tuple[float, tuple[str, ...]]:
    caps: list[float] = [requested_notional]
    side_depth = _side_depth_notional(row, trade_side=trade_side)
    capacity_notional = _positive_float(row.capacity_notional)
    reasons: list[str] = []
    if side_depth > 0.0:
        caps.append(side_depth)
    if capacity_notional > 0.0:
        caps.append(capacity_notional)
    executable = min(caps) if caps else 0.0
    if requested_notional > 0.0 and executable <= 0.0:
        reasons.append("no_executable_capacity")
    elif executable + 1e-12 < requested_notional:
        reasons.append("partial_fill")
    return executable, tuple(reasons)


def build_shadow_trade_observation(row: ShadowTradeInput) -> ShadowTradeObservation:
    market_id = _identifier(row.market_id)
    token_id = _identifier(row.token_id)
    family = _text(row.family)
    trade_side = _normalized_trade_side(row.trade_side)
    reference_price = _valid_reference_price(row.reference_price)
    requested_notional = _non_negative_float(row.requested_notional)
    structural_notional = _positive_float(row.structural_pair_recommended_notional)
    entry_ts = _non_negative_float(row.entry_ts)
    if structural_notional > 0.0:
        requested_notional = structural_notional

    blocked_reasons: list[str] = []
    if not market_id:
        blocked_reasons.append("missing_market_id")
    if not token_id:
        blocked_reasons.append("missing_token_id")
    if not trade_side:
        blocked_reasons.append("missing_trade_side")
    elif trade_side not in {"buy", "sell"}:
        blocked_reasons.append("invalid_trade_side")
    if reference_price is None:
        blocked_reasons.append("invalid_reference_price")

    if blocked_reasons:
        return ShadowTradeObservation(
            cycle_id=_safe_int(row.cycle_id),
            candidate_key=_text(row.candidate_key),
            market_id=market_id,
            token_id=token_id,
            family=family,
            trade_side=trade_side,
            observation_status="blocked",
            entry_price=None,
            simulated_fill_price=None,
            requested_notional=requested_notional,
            executable_notional=0.0,
            fee_notional=0.0,
            spread_slippage_bps=0.0,
            executable_edge_bps=0.0,
            net_entry_edge_bps=0.0,
            blocked_reasons=tuple(blocked_reasons),
            **_observation_context_kwargs(row),
            entry_ts=entry_ts,
        )

    executable_edge_bps = _finite_float(row.structural_pair_executable_edge_bps)
    best_bid = _positive_float(row.best_bid)
    best_ask = _positive_float(row.best_ask)
    fill_price = _executable_entry_price(
        trade_side=trade_side,
        reference_price=reference_price,
        best_bid=best_bid,
        best_ask=best_ask,
    )
    executable_notional, fill_reasons = _executable_notional(
        row,
        trade_side=trade_side,
        requested_notional=requested_notional,
    )
    levels = _book_levels_for_trade_side(row, trade_side=trade_side)
    walked_fill_price: float | None = None
    if levels and requested_notional > 0.0:
        walk_target = executable_notional if executable_notional > 0.0 else requested_notional
        walked_fill_price, walked_notional, _walked_unfilled = _walk_orderbook_notional(
            levels=levels,
            target_notional=walk_target,
        )
        if walked_fill_price is not None:
            fill_price = walked_fill_price
            executable_notional = min(executable_notional, walked_notional) if executable_notional > 0.0 else walked_notional
            if executable_notional + 1e-12 < requested_notional and "partial_fill" not in fill_reasons:
                fill_reasons = (*fill_reasons, "partial_fill")
            if "orderbook_walk_fill" not in fill_reasons:
                fill_reasons = (*fill_reasons, "orderbook_walk_fill")
    fees_bps = _non_negative_float(row.fees_bps)
    slippage_bps = _non_negative_float(row.slippage_bps)
    if walked_fill_price is not None:
        spread_slippage_bps = round(
            _entry_execution_bps(trade_side=trade_side, reference_price=reference_price, fill_price=fill_price) + slippage_bps,
            3,
        )
    else:
        spread_slippage_bps = _non_negative_float(row.spread_bps) + slippage_bps
    fee_notional = executable_notional * fees_bps / 10_000.0
    net_entry_edge_bps = round(executable_edge_bps - spread_slippage_bps - fees_bps, 3)
    return ShadowTradeObservation(
        cycle_id=_safe_int(row.cycle_id),
        candidate_key=_text(row.candidate_key),
        market_id=market_id,
        token_id=token_id,
        family=family,
        trade_side=trade_side,
        observation_status="observed",
        entry_price=fill_price,
        simulated_fill_price=fill_price,
        requested_notional=requested_notional,
        executable_notional=executable_notional,
        fee_notional=fee_notional,
        spread_slippage_bps=spread_slippage_bps,
        executable_edge_bps=executable_edge_bps,
        net_entry_edge_bps=net_entry_edge_bps,
        blocked_reasons=fill_reasons,
        **_observation_context_kwargs(row),
        entry_ts=entry_ts,
    )


def _json_float(value: object) -> float:
    return _finite_float(value)


def _json_optional_float(value: object) -> float | None:
    if value is None:
        return None
    number = _finite_float(value, default=math.nan)
    if not math.isfinite(number):
        return None
    return number


def _status_items(value: object) -> tuple[tuple[str, str], ...]:
    if value is None:
        return ()
    raw_items: list[tuple[object, object]] = []
    if isinstance(value, Mapping):
        raw_items = list(value.items())
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for item in value:
            if isinstance(item, Mapping):
                horizon = item.get("horizon") or item.get("key")
                status = item.get("status") or item.get("value")
                raw_items.append((horizon, status))
            elif isinstance(item, Sequence) and not isinstance(item, (str, bytes, bytearray)) and len(item) >= 2:
                raw_items.append((item[0], item[1]))
    normalized: dict[str, str] = {}
    for horizon, status in raw_items:
        horizon_text = _text(horizon)
        status_text = _text(status)
        if horizon_text and status_text:
            normalized[horizon_text] = status_text
    ordered: list[tuple[str, str]] = []
    for horizon in SHADOW_MARKOUT_HORIZONS_SECONDS:
        if horizon in normalized:
            ordered.append((horizon, normalized[horizon]))
    for horizon in sorted(set(normalized) - set(SHADOW_MARKOUT_HORIZONS_SECONDS)):
        ordered.append((horizon, normalized[horizon]))
    return tuple(ordered)


def _status_dict(value: object) -> dict[str, str]:
    return {horizon: status for horizon, status in _status_items(value)}


def shadow_trade_observation_to_dict(row: ShadowTradeObservation) -> dict[str, object]:
    return {
        "cycle_id": row.cycle_id,
        "candidate_key": _text(row.candidate_key),
        "market_id": _identifier(row.market_id),
        "token_id": _identifier(row.token_id),
        "family": _text(row.family),
        "trade_side": _normalized_trade_side(row.trade_side),
        "observation_status": _text(row.observation_status),
        "entry_price": _json_optional_float(row.entry_price),
        "simulated_fill_price": _json_optional_float(row.simulated_fill_price),
        "requested_notional": _json_float(row.requested_notional),
        "executable_notional": _json_float(row.executable_notional),
        "fee_notional": _json_float(row.fee_notional),
        "spread_slippage_bps": _json_float(row.spread_slippage_bps),
        "executable_edge_bps": _json_float(row.executable_edge_bps),
        "net_entry_edge_bps": _json_float(row.net_entry_edge_bps),
        "blocked_reasons": list(row.blocked_reasons),
        "schema_version": _safe_positive_int(row.schema_version, default=2),
        "case_id": _text(row.case_id),
        "run_id": _text(row.run_id),
        "event_type": _text(row.event_type) or "shadow_observation_snapshot",
        "event_version": _safe_positive_int(row.event_version, default=1),
        "observation_version": _safe_positive_int(row.observation_version, default=1),
        "market_title": _text(row.market_title),
        "question": _text(row.question),
        "rules": _text(row.rules),
        "outcome": _text(row.outcome),
        "outcome_names": _text(row.outcome_names),
        "event_title": _text(row.event_title),
        "condition_id": _text(row.condition_id),
        "market_url": _text(row.market_url),
        "market_category": _text(row.market_category),
        "market_category_source": _text(row.market_category_source) or "missing",
        "market_tags": _text(row.market_tags),
        "best_bid": _json_float(row.best_bid),
        "best_ask": _json_float(row.best_ask),
        "mid_price": _json_float(row.mid_price),
        "spread_bps": _json_float(row.spread_bps),
        "bid_depth_notional": _json_float(row.bid_depth_notional),
        "ask_depth_notional": _json_float(row.ask_depth_notional),
        "book_depth_notional": _json_float(row.book_depth_notional),
        "book_ts": _text(row.book_ts),
        "bid_book_levels": _text(row.bid_book_levels),
        "ask_book_levels": _text(row.ask_book_levels),
        "forecast_probability": _json_float(row.forecast_probability),
        "model_probability": _json_float(row.model_probability),
        "predicted_probability": _json_float(row.predicted_probability),
        "hybrid_probability": _json_float(row.hybrid_probability),
        "market_prior": _json_float(row.market_prior),
        "forecast_model_version": _text(row.forecast_model_version),
        "forecast_gate_reason": _text(row.forecast_gate_reason),
        "forecast_accepted": bool(row.forecast_accepted),
        "ev": _json_float(row.ev),
        "edge_bps": _json_float(row.edge_bps),
        "fees_bps": _json_float(row.fees_bps),
        "slippage_bps": _json_float(row.slippage_bps),
        "capacity_notional": _json_float(row.capacity_notional),
        "entry_ts": _json_float(row.entry_ts),
        "markout_5m_bps": _json_optional_float(row.markout_5m_bps),
        "markout_15m_bps": _json_optional_float(row.markout_15m_bps),
        "markout_30m_bps": _json_optional_float(row.markout_30m_bps),
        "markout_1h_bps": _json_optional_float(row.markout_1h_bps),
        "markout_2h_bps": _json_optional_float(row.markout_2h_bps),
        "markout_4h_bps": _json_optional_float(row.markout_4h_bps),
        "markout_24h_bps": _json_optional_float(row.markout_24h_bps),
        "markout_status_by_horizon": _status_dict(row.markout_status_by_horizon),
        "resolution_status": _text(row.resolution_status),
        "resolution_price": _json_optional_float(row.resolution_price),
        "resolved_win_loss": _text(row.resolved_win_loss),
        "gross_resolution_pnl": _json_optional_float(row.gross_resolution_pnl),
        "net_resolution_pnl": _json_optional_float(row.net_resolution_pnl),
        "outcome_source": _text(row.outcome_source),
        "outcome_checked_ts": _json_float(row.outcome_checked_ts),
    }


def _tuple_texts(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes, bytearray)):
        values = (value,)
    elif isinstance(value, Sequence):
        values = tuple(value)
    else:
        values = (value,)
    out: list[str] = []
    seen: set[str] = set()
    for item in values:
        text = _text(item)
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return tuple(out)


def _optional_finite_float(value: object) -> float | None:
    if value is None:
        return None
    number = _finite_float(value, default=math.nan)
    if not math.isfinite(number):
        return None
    return number


def shadow_trade_observation_from_dict(row: Mapping[str, object]) -> ShadowTradeObservation:
    return ShadowTradeObservation(
        cycle_id=_safe_int(row.get("cycle_id", 0)),
        candidate_key=_text(row.get("candidate_key", "")),
        market_id=_identifier(row.get("market_id", "")),
        token_id=_identifier(row.get("token_id", "")),
        family=_text(row.get("family", "")),
        trade_side=_normalized_trade_side(row.get("trade_side", "")),
        observation_status=_text(row.get("observation_status", "")) or "blocked",
        entry_price=_optional_finite_float(row.get("entry_price")),
        simulated_fill_price=_optional_finite_float(row.get("simulated_fill_price")),
        requested_notional=_non_negative_float(row.get("requested_notional", 0.0)),
        executable_notional=_non_negative_float(row.get("executable_notional", 0.0)),
        fee_notional=_non_negative_float(row.get("fee_notional", 0.0)),
        spread_slippage_bps=_optional_finite_float(row.get("spread_slippage_bps")),  # type: ignore[arg-type]
        executable_edge_bps=_finite_float(row.get("executable_edge_bps", 0.0)),
        net_entry_edge_bps=_finite_float(row.get("net_entry_edge_bps", 0.0)),
        blocked_reasons=_tuple_texts(row.get("blocked_reasons", ())),
        schema_version=_safe_positive_int(row.get("schema_version", 1), default=1),
        case_id=_text(row.get("case_id", "")),
        run_id=_text(row.get("run_id", "")),
        event_type=_text(row.get("event_type", "shadow_observation_snapshot")) or "shadow_observation_snapshot",
        event_version=_safe_positive_int(row.get("event_version", 1), default=1),
        observation_version=_safe_positive_int(row.get("observation_version", 1), default=1),
        market_title=_text(row.get("market_title", "")),
        question=_text(row.get("question", "")),
        rules=_text(row.get("rules", row.get("rules_text", ""))),
        outcome=_text(row.get("outcome", "")),
        outcome_names=_text(row.get("outcome_names", "")),
        event_title=_text(row.get("event_title", "")),
        condition_id=_text(row.get("condition_id", "")),
        market_url=_text(row.get("market_url", "")),
        market_category=_text(row.get("market_category", "")),
        market_category_source=_text(row.get("market_category_source", "missing")) or "missing",
        market_tags=_text(row.get("market_tags", "")),
        best_bid=_finite_float(row.get("best_bid", 0.0)),
        best_ask=_finite_float(row.get("best_ask", 0.0)),
        mid_price=_finite_float(row.get("mid_price", 0.0)),
        spread_bps=_finite_float(row.get("spread_bps", 0.0)),
        bid_depth_notional=_non_negative_float(row.get("bid_depth_notional", 0.0)),
        ask_depth_notional=_non_negative_float(row.get("ask_depth_notional", 0.0)),
        book_depth_notional=_non_negative_float(row.get("book_depth_notional", row.get("book_depth", 0.0))),
        book_ts=_text(row.get("book_ts", "")),
        bid_book_levels=_text(row.get("bid_book_levels", "")),
        ask_book_levels=_text(row.get("ask_book_levels", "")),
        forecast_probability=_finite_float(row.get("forecast_probability", 0.0)),
        model_probability=_finite_float(row.get("model_probability", 0.0)),
        predicted_probability=_finite_float(row.get("predicted_probability", 0.0)),
        hybrid_probability=_finite_float(row.get("hybrid_probability", 0.0)),
        market_prior=_finite_float(row.get("market_prior", 0.0)),
        forecast_model_version=_text(row.get("forecast_model_version", "")),
        forecast_gate_reason=_text(row.get("forecast_gate_reason", "")),
        forecast_accepted=bool(row.get("forecast_accepted", False)),
        ev=_finite_float(row.get("ev", 0.0)),
        edge_bps=_finite_float(row.get("edge_bps", 0.0)),
        fees_bps=_optional_finite_float(row.get("fees_bps")),  # type: ignore[arg-type]
        slippage_bps=_finite_float(row.get("slippage_bps", 0.0)),
        capacity_notional=_non_negative_float(row.get("capacity_notional", 0.0)),
        entry_ts=_non_negative_float(row.get("entry_ts", 0.0)),
        markout_5m_bps=_optional_finite_float(row.get("markout_5m_bps")),
        markout_15m_bps=_optional_finite_float(row.get("markout_15m_bps")),
        markout_30m_bps=_optional_finite_float(row.get("markout_30m_bps")),
        markout_1h_bps=_optional_finite_float(row.get("markout_1h_bps")),
        markout_2h_bps=_optional_finite_float(row.get("markout_2h_bps")),
        markout_4h_bps=_optional_finite_float(row.get("markout_4h_bps")),
        markout_24h_bps=_optional_finite_float(row.get("markout_24h_bps")),
        markout_status_by_horizon=_status_items(row.get("markout_status_by_horizon", ())),
        resolution_status=_text(row.get("resolution_status", "")),
        resolution_price=_optional_finite_float(row.get("resolution_price")),
        resolved_win_loss=_text(row.get("resolved_win_loss", "")),
        gross_resolution_pnl=_optional_finite_float(row.get("gross_resolution_pnl")),
        net_resolution_pnl=_optional_finite_float(row.get("net_resolution_pnl")),
        outcome_source=_text(row.get("outcome_source", "")),
        outcome_checked_ts=_non_negative_float(row.get("outcome_checked_ts", 0.0)),
    )


def shadow_trade_input_from_journal_entry(
    entry: DecisionJournalEntry,
    *,
    default_requested_notional: float,
) -> ShadowTradeInput:
    family = _text(entry.family)
    market_id = _identifier(entry.market_id)
    token_id = _identifier(entry.token_id)
    trade_side = _normalized_trade_side(entry.trade_side)
    hypothesis_id = _text(entry.hypothesis_id)
    default_notional = _non_negative_float(default_requested_notional)
    structural_notional = _positive_float(entry.structural_pair_recommended_notional)
    requested_notional = structural_notional if structural_notional > 0.0 else default_notional
    candidate_key = build_shadow_candidate_key(
        family=family,
        market_id=market_id,
        token_id=token_id,
        trade_side=trade_side,
        hypothesis_id=hypothesis_id,
    )

    return ShadowTradeInput(
        cycle_id=_safe_int(entry.cycle_id),
        candidate_key=candidate_key,
        hypothesis_id=hypothesis_id,
        market_id=market_id,
        token_id=token_id,
        family=family,
        trade_side=trade_side,
        decision=_text(entry.decision).lower(),
        validation_score=_finite_float(entry.validation_score),
        adjusted_score=_finite_float(entry.adjusted_score),
        reference_price=_finite_float(entry.reference_price),
        requested_notional=requested_notional,
        schema_version=_safe_positive_int(entry.schema_version, default=2),
        case_id=_text(entry.case_id)
        or "case-v1|" + "|".join(
            f"{name}={quote(value, safe='')}"
            for name, value in (
                ("cycle_id", str(_safe_int(entry.cycle_id))),
                ("candidate_key", candidate_key),
            )
        ),
        run_id=_text(entry.run_id),
        event_type=_text(entry.event_type) or "decision_logged",
        event_version=_safe_positive_int(entry.event_version, default=1),
        observation_version=_safe_positive_int(entry.observation_version, default=1),
        market_title=_text(entry.market_title),
        question=_text(entry.question),
        rules=_text(entry.rules),
        outcome=_text(entry.outcome),
        outcome_names=_text(entry.outcome_names),
        event_title=_text(entry.event_title),
        condition_id=_text(entry.condition_id),
        market_url=_text(entry.market_url),
        market_category=_text(entry.market_category),
        market_category_source=_text(entry.market_category_source) or "missing",
        market_tags=_text(entry.market_tags),
        best_bid=_finite_float(entry.best_bid),
        best_ask=_finite_float(entry.best_ask),
        mid_price=_finite_float(entry.mid_price),
        spread_bps=_finite_float(entry.spread_bps),
        bid_depth_notional=_non_negative_float(entry.bid_depth_notional),
        ask_depth_notional=_non_negative_float(entry.ask_depth_notional),
        book_depth_notional=_non_negative_float(entry.book_depth_notional),
        book_ts=_text(entry.book_ts),
        bid_book_levels=_text(entry.bid_book_levels),
        ask_book_levels=_text(entry.ask_book_levels),
        forecast_probability=_finite_float(entry.forecast_probability),
        model_probability=_finite_float(entry.model_probability),
        predicted_probability=_finite_float(entry.predicted_probability),
        hybrid_probability=_finite_float(entry.hybrid_probability),
        market_prior=_finite_float(entry.market_prior),
        forecast_model_version=_text(entry.forecast_model_version),
        forecast_gate_reason=_text(entry.forecast_gate_reason),
        forecast_accepted=bool(entry.forecast_accepted),
        ev=_finite_float(entry.ev),
        edge_bps=_finite_float(entry.edge_bps),
        fees_bps=_finite_float(entry.fees_bps),
        slippage_bps=_finite_float(entry.slippage_bps),
        capacity_notional=_non_negative_float(entry.capacity_notional),
        structural_pair_id=_text(entry.structural_pair_id),
        structural_pair_executable_edge_bps=_finite_float(entry.structural_pair_executable_edge_bps),
        structural_pair_recommended_notional=structural_notional,
        structural_leg_fill_assumptions=_text(entry.structural_leg_fill_assumptions),
        entry_ts=_non_negative_float(entry.decision_ts),
    )


def _normalized_decisions(include_decisions: AbstractSet[str] | None) -> frozenset[str]:
    if include_decisions is None:
        return DEFAULT_SHADOW_DECISIONS
    return frozenset(_text(decision).lower() for decision in include_decisions if _text(decision))


def build_shadow_trade_observations(
    entries: Sequence[DecisionJournalEntry],
    *,
    default_requested_notional: float,
    include_decisions: AbstractSet[str] | None = None,
) -> list[ShadowTradeObservation]:
    allowed_decisions = _normalized_decisions(include_decisions)
    observations: list[ShadowTradeObservation] = []
    for entry in entries:
        decision = _text(entry.decision).lower()
        if decision not in allowed_decisions:
            continue
        shadow_input = shadow_trade_input_from_journal_entry(
            entry,
            default_requested_notional=default_requested_notional,
        )
        observations.append(build_shadow_trade_observation(shadow_input))
    return observations


def _markout_bps(*, trade_side: str, entry_price: float, future_price: float) -> float:
    if trade_side == "buy":
        return (future_price - entry_price) / entry_price * 10_000.0
    if trade_side == "sell":
        return (entry_price - future_price) / entry_price * 10_000.0
    return 0.0


def _matching_price_observations(
    observation: ShadowTradeObservation,
    price_observations: Sequence[ShadowPriceObservation],
) -> list[ShadowPriceObservation]:
    market_id = _identifier(observation.market_id)
    token_id = _identifier(observation.token_id)
    matches: list[ShadowPriceObservation] = []
    for price_row in price_observations:
        if _identifier(price_row.market_id) != market_id or _identifier(price_row.token_id) != token_id:
            continue
        observed_ts = _finite_float(price_row.observed_ts, default=math.nan)
        price = _valid_markout_price(price_row.price)
        if not math.isfinite(observed_ts) or price is None:
            continue
        matches.append(
            ShadowPriceObservation(
                market_id=market_id,
                token_id=token_id,
                observed_ts=observed_ts,
                price=price,
                source=_text(price_row.source),
            )
        )
    matches.sort(key=lambda row: (row.observed_ts, row.source, row.price))
    return matches


def apply_markouts_to_shadow_observation(
    observation: ShadowTradeObservation,
    price_observations: Sequence[ShadowPriceObservation],
    *,
    horizons_seconds: Mapping[str, float] | None = None,
    max_observation_lag_seconds: float = 300.0,
) -> ShadowTradeObservation:
    horizons = dict(horizons_seconds or SHADOW_MARKOUT_HORIZONS_SECONDS)
    matching_prices = _matching_price_observations(observation, price_observations)
    status_by_horizon: dict[str, str] = {}
    values_by_horizon: dict[str, float | None] = {}
    entry_ts = _finite_float(observation.entry_ts, default=0.0)
    entry_price = _valid_reference_price(observation.entry_price)
    trade_side = _normalized_trade_side(observation.trade_side)

    for horizon, seconds in horizons.items():
        seconds = _finite_float(seconds, default=0.0)
        values_by_horizon[horizon] = None
        if observation.observation_status != "observed":
            status_by_horizon[horizon] = "blocked"
            continue
        if entry_ts <= 0.0:
            status_by_horizon[horizon] = "missing_entry_ts"
            continue
        if entry_price is None:
            status_by_horizon[horizon] = "missing_entry_price"
            continue
        if trade_side not in {"buy", "sell"}:
            status_by_horizon[horizon] = "invalid_trade_side"
            continue
        target_ts = entry_ts + seconds
        max_lag = _non_negative_float(max_observation_lag_seconds, default=300.0)
        selected = next((row for row in matching_prices if target_ts <= row.observed_ts <= target_ts + max_lag), None)
        if selected is None:
            has_late_price = any(row.observed_ts > target_ts + max_lag for row in matching_prices)
            status_by_horizon[horizon] = "stale" if has_late_price else "pending"
            continue
        values_by_horizon[horizon] = _markout_bps(trade_side=trade_side, entry_price=entry_price, future_price=selected.price)
        status_by_horizon[horizon] = "observed"

    return replace(
        observation,
        event_type="shadow_markout_updated",
        event_version=max(1, _safe_int(observation.event_version)) + 1,
        observation_version=max(1, _safe_int(observation.observation_version)) + 1,
        markout_5m_bps=values_by_horizon.get("5m"),
        markout_15m_bps=values_by_horizon.get("15m"),
        markout_30m_bps=values_by_horizon.get("30m"),
        markout_1h_bps=values_by_horizon.get("1h"),
        markout_2h_bps=values_by_horizon.get("2h"),
        markout_4h_bps=values_by_horizon.get("4h"),
        markout_24h_bps=values_by_horizon.get("24h"),
        markout_status_by_horizon=_status_items(status_by_horizon),
    )
