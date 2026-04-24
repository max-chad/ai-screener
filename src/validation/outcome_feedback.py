from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
import math

from src.validation.shadow_pnl import ShadowTradeObservation


@dataclass(frozen=True, slots=True)
class OutcomeResolution:
    market_id: str
    token_id: str
    resolution_status: str
    resolution_price: float | None = None
    outcome_source: str = ""
    outcome_checked_ts: float = 0.0


def _text(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _finite_float(value: object, *, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _optional_probability(value: object) -> float | None:
    if value is None:
        return None
    number = _finite_float(value, default=math.nan)
    if not math.isfinite(number) or number < 0.0 or number > 1.0:
        return None
    return number


def _positive_float(value: object) -> float:
    number = _finite_float(value)
    return number if number > 0.0 else 0.0


def _non_negative_float(value: object) -> float:
    number = _finite_float(value)
    return number if number >= 0.0 else 0.0


def _resolution_status(value: object) -> str:
    status = _text(value).lower()
    if status in {"resolved", "closed", "final", "settled"}:
        return "resolved"
    if status in {"", "pending", "unresolved", "open", "active"}:
        return "pending"
    return status


def _matching_outcomes(
    observation: ShadowTradeObservation,
    outcome_records: Sequence[OutcomeResolution],
) -> list[OutcomeResolution]:
    market_id = _text(observation.market_id)
    token_id = _text(observation.token_id)
    matches = [row for row in outcome_records if _text(row.market_id) == market_id and _text(row.token_id) == token_id]
    return sorted(matches, key=lambda row: (_finite_float(row.outcome_checked_ts), _text(row.outcome_source), _text(row.resolution_status)))


def _pending(observation: ShadowTradeObservation, *, status: str, outcome: OutcomeResolution | None = None) -> ShadowTradeObservation:
    return replace(
        observation,
        resolution_status=status,
        resolution_price=None,
        resolved_win_loss="",
        gross_resolution_pnl=None,
        net_resolution_pnl=None,
        outcome_source=_text(outcome.outcome_source) if outcome else "",
        outcome_checked_ts=_non_negative_float(outcome.outcome_checked_ts) if outcome else 0.0,
    )


def _win_loss(value: float) -> str:
    if value > 0.0:
        return "win"
    if value < 0.0:
        return "loss"
    return "flat"


def apply_outcome_feedback(
    observation: ShadowTradeObservation,
    outcome_records: Sequence[OutcomeResolution],
) -> ShadowTradeObservation:
    matches = _matching_outcomes(observation, outcome_records)
    if not matches:
        return _pending(observation, status="pending")
    if len(matches) > 1:
        return _pending(observation, status="ambiguous", outcome=matches[-1])

    outcome = matches[0]
    if _resolution_status(outcome.resolution_status) != "resolved":
        return _pending(observation, status="pending", outcome=outcome)

    resolution_price = _optional_probability(outcome.resolution_price)
    entry_price = _optional_probability(observation.simulated_fill_price)
    if entry_price is None:
        entry_price = _optional_probability(observation.entry_price)
    executable_notional = _positive_float(observation.executable_notional)
    fee_notional = _non_negative_float(observation.fee_notional)
    side = _text(observation.trade_side).lower()

    if observation.observation_status != "observed":
        return _pending(observation, status="blocked", outcome=outcome)
    if resolution_price is None:
        return _pending(observation, status="invalid_resolution_price", outcome=outcome)
    if entry_price is None or entry_price <= 0.0:
        return _pending(observation, status="missing_entry_price", outcome=outcome)
    if executable_notional <= 0.0:
        return _pending(observation, status="missing_executable_notional", outcome=outcome)
    if side not in {"buy", "sell"}:
        return _pending(observation, status="invalid_trade_side", outcome=outcome)

    shares = executable_notional / entry_price
    if side == "buy":
        gross = shares * (resolution_price - entry_price)
    else:
        gross = shares * (entry_price - resolution_price)
    net = gross - fee_notional

    return replace(
        observation,
        resolution_status="resolved",
        resolution_price=resolution_price,
        resolved_win_loss=_win_loss(net),
        gross_resolution_pnl=gross,
        net_resolution_pnl=net,
        outcome_source=_text(outcome.outcome_source),
        outcome_checked_ts=_non_negative_float(outcome.outcome_checked_ts),
    )


def join_outcome_feedback(
    observations: Sequence[ShadowTradeObservation],
    outcome_records: Sequence[OutcomeResolution],
) -> list[ShadowTradeObservation]:
    return [apply_outcome_feedback(observation, outcome_records) for observation in observations]
