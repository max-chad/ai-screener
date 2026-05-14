from __future__ import annotations

import math
import json
import re
import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.sim.fill_simulator import OrderbookFillResult, simulate_orderbook_fill
from src.validation.shadow_pnl import SHADOW_MARKOUT_HORIZONS_SECONDS, ShadowTradeInput, ShadowTradeObservation

EXECUTION_REPLAY_VERSION = 1
SHADOW_EXECUTION_REPLAY_ARTIFACT_VERSION = 1
_SHADOW_EXECUTION_REPLAY_ARTIFACT_FILE_RE = re.compile(r"^shadow-execution-replay-cycle-(\d+)\.json$")
_SHADOW_EXECUTION_REPLAY_REQUIRED_ROW_KEYS = (
    "execution_replay_version",
    "advisory_only",
    "not_for_runtime_policy",
    "legacy_advisory",
    "cycle_id",
    "candidate_key",
    "market_id",
    "token_id",
    "family",
    "trade_side",
    "source_event_type",
    "source_observation_status",
    "order_identity",
    "run_id",
    "quote_timestamp",
    "receive_timestamp",
    "bid_levels_used",
    "ask_levels_used",
    "intended_notional",
    "fee_source",
    "capacity_source",
    "adverse_selection_source",
    "requested_notional",
    "executable_notional",
    "unfilled_notional",
    "fill_ratio",
    "average_fill_price",
    "levels_consumed",
    "capacity_notional",
    "fee_bps",
    "fee_notional",
    "spread_slippage_bps",
    "quote_age_seconds",
    "status",
    "reasons",
    "fill_qualified",
    "markout_eligible",
    "observed_markout_bps_by_horizon",
    "net_markout_after_entry_cost_bps_by_horizon",
    "markout_status_by_horizon",
    "observed_markout_horizon_count",
    "resolution_status",
    "resolution_price",
    "resolved_win_loss",
    "gross_resolution_pnl",
    "net_resolution_pnl",
    "outcome_source",
    "outcome_checked_ts",
)
_SHADOW_EXECUTION_REPLAY_REQUIRED_TEXT_ROW_KEYS = (
    "candidate_key",
    "case_id",
    "market_id",
    "token_id",
    "family",
    "trade_side",
    "source_event_type",
    "source_observation_status",
    "order_identity",
    "run_id",
    "fee_source",
    "capacity_source",
    "adverse_selection_source",
    "status",
)
_SHADOW_EXECUTION_REPLAY_REQUIRED_FLOAT_ROW_KEYS = (
    "intended_notional",
    "requested_notional",
    "executable_notional",
    "unfilled_notional",
    "fill_ratio",
    "capacity_notional",
    "fee_bps",
    "fee_notional",
    "spread_slippage_bps",
)


@dataclass(frozen=True, slots=True)
class ShadowExecutionReplayRow:
    execution_replay_version: int
    advisory_only: bool
    not_for_runtime_policy: bool
    legacy_advisory: bool
    cycle_id: int
    candidate_key: str
    case_id: str
    market_id: str
    token_id: str
    family: str
    trade_side: str
    source_event_type: str
    source_observation_status: str
    order_identity: str
    run_id: str
    quote_timestamp: float | None
    receive_timestamp: float | None
    bid_levels_used: tuple[tuple[float, float], ...]
    ask_levels_used: tuple[tuple[float, float], ...]
    intended_notional: float
    fee_source: str
    capacity_source: str
    adverse_selection_source: str
    requested_notional: float
    executable_notional: float
    unfilled_notional: float
    fill_ratio: float
    average_fill_price: float | None
    levels_consumed: int
    capacity_notional: float
    fee_bps: float
    fee_notional: float
    spread_slippage_bps: float
    quote_age_seconds: float | None
    status: str
    reasons: tuple[str, ...]
    fill_qualified: bool
    markout_eligible: bool
    observed_markout_bps_by_horizon: Mapping[str, float] = field(default_factory=dict)
    net_markout_after_entry_cost_bps_by_horizon: Mapping[str, float] = field(default_factory=dict)
    markout_status_by_horizon: Mapping[str, str] = field(default_factory=dict)
    observed_markout_horizon_count: int = 0
    resolution_status: str = ""
    resolution_price: float | None = None
    resolved_win_loss: str = ""
    gross_resolution_pnl: float | None = None
    net_resolution_pnl: float | None = None
    outcome_source: str = ""
    outcome_checked_ts: float = 0.0


@dataclass(frozen=True, slots=True)
class ShadowExecutionReplayArtifact:
    cycle_id: int
    path: Path
    payload: Mapping[str, Any]
    rows: tuple[dict[str, Any], ...]
    row_count: int
    declared_row_count: int
    skipped_row_count: int


def _text(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _finite_float(value: object, *, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _optional_finite_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _timestamp_seconds(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, dt.datetime):
        parsed = value if value.tzinfo is not None else value.replace(tzinfo=dt.timezone.utc)
        return parsed.timestamp()
    numeric = _optional_finite_float(value)
    if numeric is not None:
        return numeric
    text = str(value).strip()
    if not text:
        return None
    numeric = _optional_finite_float(text)
    if numeric is not None:
        return numeric
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.timestamp()


def _parse_book_levels(raw: object, *, side: str) -> tuple[tuple[float, float], ...]:
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return ()
        try:
            raw = json.loads(text)
        except json.JSONDecodeError:
            return ()
    if raw is None or not isinstance(raw, Sequence) or isinstance(raw, (str, bytes, bytearray)):
        return ()
    levels: list[tuple[float, float]] = []
    for item in raw:
        if isinstance(item, Mapping):
            price_raw = item.get("price", item.get("px"))
            size_raw = item.get("size", item.get("sz", item.get("quantity")))
        elif isinstance(item, Sequence) and not isinstance(item, (str, bytes, bytearray)) and len(item) >= 2:
            price_raw = item[0]
            size_raw = item[1]
        else:
            return ()
        price = _optional_finite_float(price_raw)
        size = _optional_finite_float(size_raw)
        if price is None or size is None or price <= 0.0 or price > 1.0 or size <= 0.0:
            return ()
        levels.append((price, size))
    levels.sort(key=lambda item: item[0], reverse=side == "bid")
    return tuple(levels)


def _levels_used(levels: Sequence[tuple[float, float]], *, executable_notional: float) -> tuple[tuple[float, float], ...]:
    remaining = max(0.0, _finite_float(executable_notional))
    used: list[tuple[float, float]] = []
    for price, size in levels:
        if remaining <= 1e-9:
            break
        level_notional = price * size
        take_notional = min(remaining, level_notional)
        if take_notional <= 0.0:
            continue
        used.append((round(price, 6), round(take_notional / price, 6)))
        remaining -= take_notional
    return tuple(used)


def _order_identity(case_id: str, *, cycle_id: int, candidate_key: str, market_id: str, token_id: str) -> str:
    explicit = _text(case_id)
    if explicit:
        return f"shadow-replay:{explicit}"
    return f"shadow-replay:cycle={cycle_id}:candidate={candidate_key}:market={market_id}:token={token_id}"


def _positive_float(value: object) -> float:
    number = _finite_float(value)
    return number if number > 0.0 else 0.0


def _input_requested_notional(row: ShadowTradeInput) -> float:
    structural_notional = _positive_float(row.structural_pair_recommended_notional)
    if structural_notional > 0.0:
        return structural_notional
    return max(0.0, _finite_float(row.requested_notional))


def _observation_reference_price(row: ShadowTradeObservation) -> float:
    for value in (row.entry_price, row.simulated_fill_price, row.mid_price):
        parsed = _optional_finite_float(value)
        if parsed is not None and parsed > 0.0:
            return parsed
    return 0.0


def _fill_qualified(result: OrderbookFillResult, *, min_fill_ratio: float) -> bool:
    threshold = max(0.0, min(1.0, _finite_float(min_fill_ratio)))
    return result.status in {"full", "partial"} and result.fill_ratio + 1e-12 >= threshold


def _markout_eligible(
    result: OrderbookFillResult,
    *,
    fill_qualified: bool,
    min_fill_ratio: float,
    max_quote_age_seconds: float,
) -> bool:
    threshold = max(0.0, min(1.0, _finite_float(min_fill_ratio, default=1.0)))
    max_age = max(0.0, _finite_float(max_quote_age_seconds, default=300.0))
    return (
        fill_qualified
        and result.fill_ratio + 1e-12 >= threshold
        and result.quote_age_seconds is not None
        and result.quote_age_seconds <= max_age + 1e-12
    )


def _observed_markouts_by_horizon(row: ShadowTradeObservation) -> dict[str, float]:
    if _text(row.observation_status).lower() != "observed":
        return {}
    raw_by_horizon = {
        "5m": row.markout_5m_bps,
        "15m": row.markout_15m_bps,
        "30m": row.markout_30m_bps,
        "1h": row.markout_1h_bps,
        "2h": row.markout_2h_bps,
        "4h": row.markout_4h_bps,
        "24h": row.markout_24h_bps,
    }
    statuses = _markout_statuses_by_horizon(row)
    observed: dict[str, float] = {}
    for horizon in SHADOW_MARKOUT_HORIZONS_SECONDS:
        if statuses.get(horizon, "").lower() != "observed":
            continue
        value = _optional_finite_float(raw_by_horizon.get(horizon))
        if value is not None:
            observed[horizon] = value
    return observed


def _markout_statuses_by_horizon(row: ShadowTradeObservation) -> dict[str, str]:
    raw = row.markout_status_by_horizon
    items: list[tuple[object, object]] = []
    if isinstance(raw, Mapping):
        items = list(raw.items())
    elif isinstance(raw, Sequence) and not isinstance(raw, (str, bytes, bytearray)):
        for item in raw:
            if isinstance(item, Mapping):
                items.append((item.get("horizon") or item.get("key"), item.get("status") or item.get("value")))
            elif isinstance(item, Sequence) and not isinstance(item, (str, bytes, bytearray)) and len(item) >= 2:
                items.append((item[0], item[1]))
    normalized = {
        str(horizon).strip(): str(status).strip()
        for horizon, status in items
        if str(horizon).strip() and str(status).strip()
    }
    ordered: dict[str, str] = {}
    for horizon in SHADOW_MARKOUT_HORIZONS_SECONDS:
        if horizon in normalized:
            ordered[horizon] = normalized[horizon]
    for horizon in sorted(set(normalized) - set(SHADOW_MARKOUT_HORIZONS_SECONDS)):
        ordered[horizon] = normalized[horizon]
    return ordered


def _net_markouts_after_entry_cost(
    markouts: Mapping[str, float],
    *,
    entry_cost_bps: float,
) -> dict[str, float]:
    cost = max(0.0, _finite_float(entry_cost_bps))
    return {horizon: round(markout - cost, 6) for horizon, markout in markouts.items()}


def _resolved_outcome_fields(row: ShadowTradeObservation) -> dict[str, object]:
    status = _text(row.resolution_status).lower()
    outcome_source = _text(row.outcome_source)
    outcome_checked_ts = max(0.0, _finite_float(row.outcome_checked_ts))
    if status != "resolved" or _text(row.observation_status).lower() != "observed":
        return {
            "resolution_status": status,
            "resolution_price": None,
            "resolved_win_loss": "",
            "gross_resolution_pnl": None,
            "net_resolution_pnl": None,
            "outcome_source": outcome_source,
            "outcome_checked_ts": outcome_checked_ts,
        }
    net_pnl = _optional_finite_float(row.net_resolution_pnl)
    gross_pnl = _optional_finite_float(row.gross_resolution_pnl)
    resolution_price = _optional_finite_float(row.resolution_price)
    if net_pnl is None:
        return {
            "resolution_status": status,
            "resolution_price": None,
            "resolved_win_loss": "",
            "gross_resolution_pnl": None,
            "net_resolution_pnl": None,
            "outcome_source": outcome_source,
            "outcome_checked_ts": outcome_checked_ts,
        }
    return {
        "resolution_status": status,
        "resolution_price": resolution_price,
        "resolved_win_loss": _text(row.resolved_win_loss).lower(),
        "gross_resolution_pnl": gross_pnl,
        "net_resolution_pnl": net_pnl,
        "outcome_source": outcome_source,
        "outcome_checked_ts": outcome_checked_ts,
    }


def _optional_text_mapping_value(fields: Mapping[str, object], key: str) -> str:
    return _text(fields.get(key))


def _optional_float_mapping_value(fields: Mapping[str, object], key: str) -> float | None:
    value = fields.get(key)
    return value if isinstance(value, float) else None


def _row_from_fill(
    *,
    fill: OrderbookFillResult,
    cycle_id: int,
    candidate_key: str,
    case_id: str,
    market_id: str,
    token_id: str,
    family: str,
    trade_side: str,
    source_event_type: str,
    source_observation_status: str,
    legacy_advisory: bool,
    run_id: str,
    quote_timestamp: object | None,
    receive_timestamp: object | None,
    bid_book_levels: object,
    ask_book_levels: object,
    fill_qualified_min_ratio: float,
    markout_min_fill_ratio: float,
    max_quote_age_seconds: float,
    observed_markout_bps_by_horizon: Mapping[str, float] | None = None,
    markout_status_by_horizon: Mapping[str, str] | None = None,
    entry_cost_bps: float | None = None,
    resolved_outcome_fields: Mapping[str, object] | None = None,
    extra_block_reasons: Sequence[str] = (),
) -> ShadowExecutionReplayRow:
    block_reasons = tuple(str(reason) for reason in extra_block_reasons if str(reason))
    fill_qualified = False if block_reasons else _fill_qualified(fill, min_fill_ratio=fill_qualified_min_ratio)
    markout_eligible = False if block_reasons else _markout_eligible(
        fill,
        fill_qualified=fill_qualified,
        min_fill_ratio=markout_min_fill_ratio,
        max_quote_age_seconds=max_quote_age_seconds,
    )
    observed_markouts = {} if block_reasons else dict(observed_markout_bps_by_horizon or {})
    outcome_fields = dict(resolved_outcome_fields or {})
    cost_bps = fill.spread_slippage_bps + fill.fee_bps if entry_cost_bps is None else entry_cost_bps
    net_markouts = _net_markouts_after_entry_cost(observed_markouts, entry_cost_bps=cost_bps)
    status = "blocked" if block_reasons else fill.status
    reasons = tuple(dict.fromkeys((*fill.reasons, *block_reasons)))
    quote_ts = _timestamp_seconds(quote_timestamp)
    receive_ts = _timestamp_seconds(receive_timestamp)
    bid_levels = _parse_book_levels(bid_book_levels, side="bid")
    ask_levels = _parse_book_levels(ask_book_levels, side="ask")
    bid_used = _levels_used(bid_levels, executable_notional=fill.executable_notional) if trade_side == "sell" else ()
    ask_used = _levels_used(ask_levels, executable_notional=fill.executable_notional) if trade_side == "buy" else ()
    capacity_source = "ask_book_levels" if trade_side == "buy" and ask_levels else "bid_book_levels" if trade_side == "sell" and bid_levels else "missing"
    adverse_selection_source = "quote_timestamp_vs_receive_timestamp" if quote_ts is not None and receive_ts is not None else "missing"
    return ShadowExecutionReplayRow(
        execution_replay_version=EXECUTION_REPLAY_VERSION,
        advisory_only=True,
        not_for_runtime_policy=True,
        legacy_advisory=legacy_advisory,
        cycle_id=cycle_id,
        candidate_key=candidate_key,
        case_id=case_id,
        market_id=market_id,
        token_id=token_id,
        family=family,
        trade_side=trade_side,
        source_event_type=source_event_type,
        source_observation_status=source_observation_status,
        order_identity=_order_identity(
            case_id,
            cycle_id=cycle_id,
            candidate_key=candidate_key,
            market_id=market_id,
            token_id=token_id,
        ),
        run_id=_text(run_id),
        quote_timestamp=quote_ts,
        receive_timestamp=receive_ts,
        bid_levels_used=bid_used,
        ask_levels_used=ask_used,
        intended_notional=fill.requested_notional,
        fee_source=_text(fill.fee_source) or "missing",
        capacity_source=capacity_source,
        adverse_selection_source=adverse_selection_source,
        requested_notional=fill.requested_notional,
        executable_notional=fill.executable_notional,
        unfilled_notional=fill.unfilled_notional,
        fill_ratio=fill.fill_ratio,
        average_fill_price=fill.average_fill_price,
        levels_consumed=fill.levels_consumed,
        capacity_notional=fill.capacity_notional,
        fee_bps=fill.fee_bps,
        fee_notional=fill.fee_notional,
        spread_slippage_bps=fill.spread_slippage_bps,
        quote_age_seconds=fill.quote_age_seconds,
        status=status,
        reasons=reasons,
        fill_qualified=fill_qualified,
        markout_eligible=markout_eligible,
        observed_markout_bps_by_horizon=observed_markouts,
        net_markout_after_entry_cost_bps_by_horizon=net_markouts,
        markout_status_by_horizon=dict(markout_status_by_horizon or {}),
        observed_markout_horizon_count=len(observed_markouts),
        resolution_status=_optional_text_mapping_value(outcome_fields, "resolution_status"),
        resolution_price=_optional_float_mapping_value(outcome_fields, "resolution_price"),
        resolved_win_loss=_optional_text_mapping_value(outcome_fields, "resolved_win_loss"),
        gross_resolution_pnl=_optional_float_mapping_value(outcome_fields, "gross_resolution_pnl"),
        net_resolution_pnl=_optional_float_mapping_value(outcome_fields, "net_resolution_pnl"),
        outcome_source=_optional_text_mapping_value(outcome_fields, "outcome_source"),
        outcome_checked_ts=_finite_float(outcome_fields.get("outcome_checked_ts")),
    )


def replay_shadow_trade_input(
    row: ShadowTradeInput,
    *,
    as_of_timestamp: object | None = None,
    max_quote_age_seconds: float = 300.0,
    fill_qualified_min_ratio: float = 1e-9,
    markout_min_fill_ratio: float = 1.0,
) -> ShadowExecutionReplayRow:
    as_of = row.entry_ts if as_of_timestamp is None else as_of_timestamp
    trade_side = _text(row.trade_side).lower()
    fee_bps = _optional_finite_float(row.fees_bps)
    extra_block_reasons = () if fee_bps is not None else ("missing_fee_bps",)
    fill = simulate_orderbook_fill(
        action=trade_side,
        requested_notional=_input_requested_notional(row),
        bid_book_levels=row.bid_book_levels,
        ask_book_levels=row.ask_book_levels,
        reference_price=_finite_float(row.reference_price),
        quote_timestamp=row.book_ts,
        as_of_timestamp=as_of,
        max_quote_age_seconds=max_quote_age_seconds,
        fee_bps=fee_bps or 0.0,
    )
    return _row_from_fill(
        fill=fill,
        cycle_id=int(_finite_float(row.cycle_id)),
        candidate_key=_text(row.candidate_key),
        case_id=_text(row.case_id),
        market_id=_text(row.market_id),
        token_id=_text(row.token_id),
        family=_text(row.family),
        trade_side=trade_side,
        source_event_type=_text(row.event_type),
        source_observation_status="input",
        legacy_advisory=False,
        run_id=_text(row.run_id),
        quote_timestamp=row.book_ts,
        receive_timestamp=as_of,
        bid_book_levels=row.bid_book_levels,
        ask_book_levels=row.ask_book_levels,
        fill_qualified_min_ratio=fill_qualified_min_ratio,
        markout_min_fill_ratio=markout_min_fill_ratio,
        max_quote_age_seconds=max_quote_age_seconds,
        extra_block_reasons=extra_block_reasons,
    )


def replay_shadow_trade_observation(
    row: ShadowTradeObservation,
    *,
    as_of_timestamp: object | None = None,
    max_quote_age_seconds: float = 300.0,
    fill_qualified_min_ratio: float = 1e-9,
    markout_min_fill_ratio: float = 1.0,
) -> ShadowExecutionReplayRow:
    as_of = row.entry_ts if as_of_timestamp is None else as_of_timestamp
    trade_side = _text(row.trade_side).lower()
    fee_bps = _optional_finite_float(row.fees_bps)
    spread_slippage_bps = _optional_finite_float(row.spread_slippage_bps)
    extra_block_reasons = tuple(
        reason
        for reason, value in (
            ("missing_fee_bps", fee_bps),
            ("missing_spread_slippage_bps", spread_slippage_bps),
        )
        if value is None
    )
    fill = simulate_orderbook_fill(
        action=trade_side,
        requested_notional=max(0.0, _finite_float(row.requested_notional)),
        bid_book_levels=row.bid_book_levels,
        ask_book_levels=row.ask_book_levels,
        reference_price=_observation_reference_price(row),
        quote_timestamp=row.book_ts,
        as_of_timestamp=as_of,
        max_quote_age_seconds=max_quote_age_seconds,
        fee_bps=fee_bps or 0.0,
    )
    return _row_from_fill(
        fill=fill,
        cycle_id=int(_finite_float(row.cycle_id)),
        candidate_key=_text(row.candidate_key),
        case_id=_text(row.case_id),
        market_id=_text(row.market_id),
        token_id=_text(row.token_id),
        family=_text(row.family),
        trade_side=trade_side,
        source_event_type=_text(row.event_type),
        source_observation_status=_text(row.observation_status),
        legacy_advisory=True,
        run_id=_text(row.run_id),
        quote_timestamp=row.book_ts,
        receive_timestamp=as_of,
        bid_book_levels=row.bid_book_levels,
        ask_book_levels=row.ask_book_levels,
        fill_qualified_min_ratio=fill_qualified_min_ratio,
        markout_min_fill_ratio=markout_min_fill_ratio,
        max_quote_age_seconds=max_quote_age_seconds,
        observed_markout_bps_by_horizon=_observed_markouts_by_horizon(row),
        markout_status_by_horizon=_markout_statuses_by_horizon(row),
        entry_cost_bps=(spread_slippage_bps + fee_bps) if spread_slippage_bps is not None and fee_bps is not None else None,
        resolved_outcome_fields=_resolved_outcome_fields(row),
        extra_block_reasons=extra_block_reasons,
    )


def build_shadow_execution_replay(
    rows: Sequence[ShadowTradeInput | ShadowTradeObservation],
    *,
    as_of_timestamp: object | None = None,
    max_quote_age_seconds: float = 300.0,
    fill_qualified_min_ratio: float = 1e-9,
    markout_min_fill_ratio: float = 1.0,
) -> list[ShadowExecutionReplayRow]:
    replay_rows: list[ShadowExecutionReplayRow] = []
    for row in rows:
        if isinstance(row, ShadowTradeInput):
            replay_rows.append(
                replay_shadow_trade_input(
                    row,
                    as_of_timestamp=as_of_timestamp,
                    max_quote_age_seconds=max_quote_age_seconds,
                    fill_qualified_min_ratio=fill_qualified_min_ratio,
                    markout_min_fill_ratio=markout_min_fill_ratio,
                )
            )
            continue
        replay_rows.append(
            replay_shadow_trade_observation(
                row,
                as_of_timestamp=as_of_timestamp,
                max_quote_age_seconds=max_quote_age_seconds,
                fill_qualified_min_ratio=fill_qualified_min_ratio,
                markout_min_fill_ratio=markout_min_fill_ratio,
            )
        )
    replay_rows.sort(key=lambda item: (item.cycle_id, item.family, item.market_id, item.candidate_key))
    return replay_rows


def _sorted_counts(counts: dict[str, int]) -> dict[str, int]:
    return {key: counts[key] for key in sorted(counts) if counts[key] > 0}


def summarize_shadow_execution_replay(rows: Sequence[ShadowExecutionReplayRow]) -> dict[str, Any]:
    status_counts: dict[str, int] = {}
    reason_counts: dict[str, int] = {}
    quote_freshness_reasons = {"quote_stale", "quote_age_missing", "quote_from_future"}
    for row in rows:
        status = _text(row.status) or "unknown"
        status_counts[status] = status_counts.get(status, 0) + 1
        for reason in row.reasons:
            normalized = _text(reason)
            if normalized:
                reason_counts[normalized] = reason_counts.get(normalized, 0) + 1

    return {
        "execution_replay_version": EXECUTION_REPLAY_VERSION,
        "execution_replay_advisory_only": True,
        "execution_replay_not_for_runtime_policy": True,
        "execution_replay_total_count": len(rows),
        "execution_replay_fill_qualified_count": sum(1 for row in rows if row.fill_qualified),
        "execution_replay_markout_eligible_count": sum(1 for row in rows if row.markout_eligible),
        "execution_replay_blocked_count": sum(1 for row in rows if row.status == "blocked"),
        "execution_replay_quote_freshness_blocked_count": sum(
            1 for row in rows if any(reason in quote_freshness_reasons for reason in row.reasons)
        ),
        "execution_replay_quote_from_future_count": sum(1 for row in rows if "quote_from_future" in row.reasons),
        "execution_replay_quote_stale_count": sum(1 for row in rows if "quote_stale" in row.reasons),
        "execution_replay_quote_age_missing_count": sum(1 for row in rows if "quote_age_missing" in row.reasons),
        "execution_replay_quote_freshness_reason_counts": _sorted_counts(
            {reason: reason_counts.get(reason, 0) for reason in quote_freshness_reasons}
        ),
        "execution_replay_status_counts": _sorted_counts(status_counts),
        "execution_replay_reason_counts": _sorted_counts(reason_counts),
    }


def shadow_execution_replay_row_to_dict(row: ShadowExecutionReplayRow) -> dict[str, Any]:
    return {
        "execution_replay_version": row.execution_replay_version,
        "advisory_only": row.advisory_only,
        "not_for_runtime_policy": row.not_for_runtime_policy,
        "legacy_advisory": row.legacy_advisory,
        "cycle_id": row.cycle_id,
        "candidate_key": row.candidate_key,
        "case_id": row.case_id,
        "market_id": row.market_id,
        "token_id": row.token_id,
        "family": row.family,
        "trade_side": row.trade_side,
        "source_event_type": row.source_event_type,
        "source_observation_status": row.source_observation_status,
        "order_identity": row.order_identity,
        "run_id": row.run_id,
        "quote_timestamp": row.quote_timestamp,
        "receive_timestamp": row.receive_timestamp,
        "bid_levels_used": [list(level) for level in row.bid_levels_used],
        "ask_levels_used": [list(level) for level in row.ask_levels_used],
        "intended_notional": row.intended_notional,
        "fee_source": row.fee_source,
        "capacity_source": row.capacity_source,
        "adverse_selection_source": row.adverse_selection_source,
        "requested_notional": row.requested_notional,
        "executable_notional": row.executable_notional,
        "unfilled_notional": row.unfilled_notional,
        "fill_ratio": row.fill_ratio,
        "average_fill_price": row.average_fill_price,
        "levels_consumed": row.levels_consumed,
        "capacity_notional": row.capacity_notional,
        "fee_bps": row.fee_bps,
        "fee_notional": row.fee_notional,
        "spread_slippage_bps": row.spread_slippage_bps,
        "quote_age_seconds": row.quote_age_seconds,
        "status": row.status,
        "reasons": list(row.reasons),
        "fill_qualified": row.fill_qualified,
        "markout_eligible": row.markout_eligible,
        "observed_markout_bps_by_horizon": dict(row.observed_markout_bps_by_horizon),
        "net_markout_after_entry_cost_bps_by_horizon": dict(row.net_markout_after_entry_cost_bps_by_horizon),
        "markout_status_by_horizon": dict(row.markout_status_by_horizon),
        "observed_markout_horizon_count": row.observed_markout_horizon_count,
        "cost_adjusted_markout_advisory_only": True,
        "cost_adjusted_markout_not_for_runtime_policy": True,
        "resolution_status": row.resolution_status,
        "resolution_price": row.resolution_price,
        "resolved_win_loss": row.resolved_win_loss,
        "gross_resolution_pnl": row.gross_resolution_pnl,
        "net_resolution_pnl": row.net_resolution_pnl,
        "outcome_source": row.outcome_source,
        "outcome_checked_ts": row.outcome_checked_ts,
        "resolved_outcome_advisory_only": True,
        "resolved_outcome_not_for_runtime_policy": True,
    }


def build_shadow_execution_replay_artifact(
    cycle_id: int,
    replay_rows: Sequence[ShadowExecutionReplayRow],
) -> dict[str, Any]:
    rows_payload = [shadow_execution_replay_row_to_dict(row) for row in replay_rows]
    summary = summarize_shadow_execution_replay(replay_rows)
    return {
        "schema_version": SHADOW_EXECUTION_REPLAY_ARTIFACT_VERSION,
        "schema_name": "shadow_execution_replay_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "cycle_id": int(_coerce_optional_int(cycle_id, default=0)),
        "execution_replay_version": EXECUTION_REPLAY_VERSION,
        "summary": summary,
        "row_count": len(rows_payload),
        "rows": rows_payload,
    }


def summarize_shadow_execution_replay_artifacts(
    artifacts: Sequence[ShadowExecutionReplayArtifact],
) -> dict[str, Any]:
    total_declared_rows = 0
    total_rows = 0
    total_skipped_rows = 0
    for artifact in artifacts:
        total_declared_rows += max(0, artifact.declared_row_count)
        total_rows += max(0, artifact.row_count)
        total_skipped_rows += max(0, artifact.skipped_row_count)

    return {
        "shadow_execution_replay_artifact_version": SHADOW_EXECUTION_REPLAY_ARTIFACT_VERSION,
        "shadow_execution_replay_artifact_count": len(artifacts),
        "shadow_execution_replay_artifact_declared_row_count": total_declared_rows,
        "shadow_execution_replay_artifact_loaded_row_count": total_rows,
        "shadow_execution_replay_artifact_skipped_row_count": total_skipped_rows,
    }


def load_shadow_execution_replay_artifacts(
    artifacts_dir: str | Path,
    *,
    latest_n: int | None = None,
    strict_schema: bool = False,
) -> tuple[ShadowExecutionReplayArtifact, ...]:
    if latest_n is not None and latest_n <= 0:
        return ()

    artifacts: list[ShadowExecutionReplayArtifact] = []
    for artifact_path in Path(artifacts_dir).glob("shadow-execution-replay-cycle-*.json"):
        filename_cycle_id = _filename_shadow_execution_replay_cycle_id(artifact_path)
        if filename_cycle_id is None:
            continue

        raw_payload = _load_json_object(artifact_path)
        if raw_payload is None:
            continue

        payload = _coerce_mapping(raw_payload)
        payload_cycle_id = _coerce_optional_int(payload.get("cycle_id"))
        if payload_cycle_id is None or payload_cycle_id != filename_cycle_id:
            continue
        if _coerce_optional_int(payload.get("schema_version"), default=0) != SHADOW_EXECUTION_REPLAY_ARTIFACT_VERSION:
            continue
        if payload.get("advisory_only") is not True or payload.get("not_for_runtime_policy") is not True:
            continue
        if _coerce_optional_int(payload.get("execution_replay_version"), default=0) != EXECUTION_REPLAY_VERSION:
            continue
        if payload.get("schema_name") != "shadow_execution_replay_v1":
            continue

        rows, skipped_row_count = _load_shadow_execution_replay_rows(payload, filename_cycle_id)
        declared_row_count = _coerce_optional_int(payload.get("row_count"), default=0)
        if strict_schema:
            if declared_row_count is None or declared_row_count < 0:
                raise ValueError(
                    f"shadow_execution_replay_artifact_row_count_invalid:{artifact_path.name}"
                )
            actual_row_count = len(rows) + skipped_row_count
            if declared_row_count != actual_row_count:
                raise ValueError(
                    "shadow_execution_replay_artifact_row_count_mismatch:"
                    f"{artifact_path.name}:declared={declared_row_count}:actual={actual_row_count}"
                )
        artifacts.append(
            ShadowExecutionReplayArtifact(
                cycle_id=filename_cycle_id,
                path=artifact_path,
                payload=payload,
                rows=rows,
                row_count=len(rows),
                declared_row_count=declared_row_count,
                skipped_row_count=skipped_row_count,
            )
        )

    artifacts.sort(key=lambda artifact: (artifact.cycle_id, artifact.path.name))
    if latest_n is not None:
        selected_cycle_ids = {artifact.cycle_id for artifact in artifacts}
        selected_cycle_ids = set(sorted(selected_cycle_ids)[-latest_n:])
        artifacts = [artifact for artifact in artifacts if artifact.cycle_id in selected_cycle_ids]
    return tuple(artifacts)


def _filename_shadow_execution_replay_cycle_id(path: Path) -> int | None:
    match = _SHADOW_EXECUTION_REPLAY_ARTIFACT_FILE_RE.match(path.name)
    if match is None:
        return None
    return int(match.group(1))


def _coerce_optional_int(value: object, *, default: int | None = None) -> int | None:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isfinite(value) and value.is_integer():
            return int(value)
        return default
    if isinstance(value, str):
        text = value.strip()
        if text and text.lstrip("-").isdigit():
            return int(text)
    return default


def _coerce_mapping(payload: object) -> dict[str, Any]:
    if isinstance(payload, Mapping):
        return {str(key): value for key, value in payload.items()}
    return {}


def _load_json_object(path: Path) -> Any | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return payload


def _load_shadow_execution_replay_rows(
    payload: Mapping[str, Any],
    cycle_id: int,
) -> tuple[tuple[dict[str, Any], ...], int]:
    raw_rows = payload.get("rows", ())
    if not isinstance(raw_rows, Sequence) or isinstance(raw_rows, (str, bytes, bytearray)):
        declared_row_count = _coerce_optional_int(payload.get("row_count"), default=0)
        return (), max(0, declared_row_count)

    valid_rows: list[dict[str, Any]] = []
    skipped = 0
    for row in raw_rows:
        if not isinstance(row, Mapping):
            skipped += 1
            continue
        parsed = _coerce_mapping(row)
        if not _is_valid_shadow_execution_replay_row(parsed, cycle_id):
            skipped += 1
            continue
        valid_rows.append(parsed)

    return tuple(valid_rows), skipped


def _is_finite_number(value: object) -> bool:
    if isinstance(value, bool):
        return False
    if not isinstance(value, int | float):
        return False
    return math.isfinite(float(value))


def _is_valid_level_list(value: object) -> bool:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        return False
    for level in value:
        if not isinstance(level, Sequence) or isinstance(level, (str, bytes, bytearray)) or len(level) != 2:
            return False
        if not _is_finite_number(level[0]) or not _is_finite_number(level[1]):
            return False
        if float(level[0]) <= 0.0 or float(level[0]) > 1.0 or float(level[1]) <= 0.0:
            return False
    return True


def _level_notional(value: object) -> float | None:
    if not _is_valid_level_list(value):
        return None
    total = 0.0
    assert isinstance(value, Sequence)
    for level in value:
        assert isinstance(level, Sequence)
        total += float(level[0]) * float(level[1])
    return total


def _is_text_mapping(value: object) -> bool:
    if not isinstance(value, Mapping):
        return False
    return all(isinstance(key, str) and key.strip() and isinstance(item, str) and item.strip() for key, item in value.items())


def _is_finite_number_mapping(value: object) -> bool:
    if not isinstance(value, Mapping):
        return False
    return all(isinstance(key, str) and key.strip() and _is_finite_number(item) for key, item in value.items())


def _has_strict_markout_evidence(row: Mapping[str, Any]) -> bool:
    statuses = row.get("markout_status_by_horizon")
    observed = row.get("observed_markout_bps_by_horizon")
    net = row.get("net_markout_after_entry_cost_bps_by_horizon")
    if not _is_text_mapping(statuses) or not _is_finite_number_mapping(observed) or not _is_finite_number_mapping(net):
        return False
    assert isinstance(statuses, Mapping)
    assert isinstance(observed, Mapping)
    assert isinstance(net, Mapping)
    observed_horizons = {str(horizon) for horizon, status in statuses.items() if str(status).strip().lower() == "observed"}
    if set(observed) != observed_horizons or set(net) != observed_horizons:
        return False
    count = row.get("observed_markout_horizon_count")
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        return False
    return count == len(observed_horizons)


def _has_strict_closeout_evidence(row: Mapping[str, Any]) -> bool:
    status = _text(row.get("resolution_status")).lower()
    win_loss = _text(row.get("resolved_win_loss")).lower()
    if row.get("outcome_checked_ts") is not None and not _is_finite_number(row.get("outcome_checked_ts")):
        return False
    if status != "resolved":
        return (
            win_loss == ""
            and row.get("resolution_price") is None
            and row.get("gross_resolution_pnl") is None
            and row.get("net_resolution_pnl") is None
        )
    if win_loss not in {"win", "loss"}:
        return False
    if not _is_finite_number(row.get("resolution_price")):
        return False
    if not _is_finite_number(row.get("gross_resolution_pnl")) or not _is_finite_number(row.get("net_resolution_pnl")):
        return False
    return bool(_text(row.get("outcome_source")))


def _is_valid_shadow_execution_replay_row(row: Mapping[str, Any], cycle_id: int) -> bool:
    if any(field not in row for field in _SHADOW_EXECUTION_REPLAY_REQUIRED_ROW_KEYS):
        return False
    if _coerce_optional_int(row.get("execution_replay_version"), default=0) != EXECUTION_REPLAY_VERSION:
        return False
    if _coerce_optional_int(row.get("cycle_id"), default=-1) != cycle_id:
        return False
    if row.get("advisory_only") is not True or row.get("not_for_runtime_policy") is not True:
        return False
    if not isinstance(row.get("legacy_advisory"), bool):
        return False
    if not isinstance(row.get("fill_qualified"), bool) or not isinstance(row.get("markout_eligible"), bool):
        return False
    if not isinstance(row.get("levels_consumed"), int) or isinstance(row.get("levels_consumed"), bool):
        return False
    if row.get("average_fill_price") is not None and not _is_finite_number(row.get("average_fill_price")):
        return False
    if not _is_finite_number(row.get("quote_timestamp")):
        return False
    if not _is_finite_number(row.get("receive_timestamp")):
        return False
    if row.get("quote_age_seconds") is not None and not _is_finite_number(row.get("quote_age_seconds")):
        return False
    if any(not isinstance(row.get(field), str) for field in _SHADOW_EXECUTION_REPLAY_REQUIRED_TEXT_ROW_KEYS):
        return False
    if any(not str(row.get(field, "")).strip() for field in ("order_identity", "run_id")):
        return False
    if any(
        str(row.get(field, "")).strip() in {"", "missing"}
        for field in ("fee_source", "capacity_source", "adverse_selection_source")
    ):
        return False
    bid_notional = _level_notional(row.get("bid_levels_used"))
    ask_notional = _level_notional(row.get("ask_levels_used"))
    if bid_notional is None or ask_notional is None:
        return False
    if any(not _is_finite_number(row.get(field)) for field in _SHADOW_EXECUTION_REPLAY_REQUIRED_FLOAT_ROW_KEYS):
        return False
    executable_notional = float(row["executable_notional"])
    if executable_notional > 1e-9:
        trade_side = str(row.get("trade_side", "")).strip().lower()
        active_notional = ask_notional if trade_side == "buy" else bid_notional if trade_side == "sell" else None
        if active_notional is None or active_notional <= 0.0:
            return False
        if not math.isclose(active_notional, executable_notional, rel_tol=1e-6, abs_tol=1e-6):
            return False
    if not _has_strict_markout_evidence(row):
        return False
    if not _has_strict_closeout_evidence(row):
        return False
    reasons = row.get("reasons")
    if not isinstance(reasons, Sequence) or isinstance(reasons, (str, bytes, bytearray)):
        return False
    if any(not isinstance(reason, str) for reason in reasons):
        return False
    return True
