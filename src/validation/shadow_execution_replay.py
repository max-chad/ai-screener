from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from src.sim.fill_simulator import OrderbookFillResult, simulate_orderbook_fill
from src.validation.shadow_pnl import ShadowTradeInput, ShadowTradeObservation

EXECUTION_REPLAY_VERSION = 1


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
    fill_qualified_min_ratio: float,
    markout_min_fill_ratio: float,
    max_quote_age_seconds: float,
) -> ShadowExecutionReplayRow:
    fill_qualified = _fill_qualified(fill, min_fill_ratio=fill_qualified_min_ratio)
    markout_eligible = _markout_eligible(
        fill,
        fill_qualified=fill_qualified,
        min_fill_ratio=markout_min_fill_ratio,
        max_quote_age_seconds=max_quote_age_seconds,
    )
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
        status=fill.status,
        reasons=fill.reasons,
        fill_qualified=fill_qualified,
        markout_eligible=markout_eligible,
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
    fill = simulate_orderbook_fill(
        action=trade_side,
        requested_notional=_input_requested_notional(row),
        bid_book_levels=row.bid_book_levels,
        ask_book_levels=row.ask_book_levels,
        reference_price=_finite_float(row.reference_price),
        quote_timestamp=row.book_ts,
        as_of_timestamp=as_of,
        max_quote_age_seconds=max_quote_age_seconds,
        fee_bps=_finite_float(row.fees_bps),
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
        fill_qualified_min_ratio=fill_qualified_min_ratio,
        markout_min_fill_ratio=markout_min_fill_ratio,
        max_quote_age_seconds=max_quote_age_seconds,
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
    fill = simulate_orderbook_fill(
        action=trade_side,
        requested_notional=max(0.0, _finite_float(row.requested_notional)),
        bid_book_levels=row.bid_book_levels,
        ask_book_levels=row.ask_book_levels,
        reference_price=_observation_reference_price(row),
        quote_timestamp=row.book_ts,
        as_of_timestamp=as_of,
        max_quote_age_seconds=max_quote_age_seconds,
        fee_bps=_finite_float(row.fees_bps),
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
        fill_qualified_min_ratio=fill_qualified_min_ratio,
        markout_min_fill_ratio=markout_min_fill_ratio,
        max_quote_age_seconds=max_quote_age_seconds,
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
        "execution_replay_quote_stale_count": sum(1 for row in rows if "quote_stale" in row.reasons),
        "execution_replay_quote_age_missing_count": sum(1 for row in rows if "quote_age_missing" in row.reasons),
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
    }
