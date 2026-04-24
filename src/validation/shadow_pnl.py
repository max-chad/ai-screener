from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import math
from typing import AbstractSet
from urllib.parse import quote

from src.storage import DecisionJournalEntry


DEFAULT_SHADOW_DECISIONS = frozenset({"promote", "monitor"})
_INVALID_IDENTIFIER_TEXTS = frozenset({"nan", "none", "null", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"})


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
    structural_pair_id: str = ""
    structural_pair_executable_edge_bps: float = 0.0
    structural_pair_recommended_notional: float = 0.0
    structural_leg_fill_assumptions: str = ""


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


def build_shadow_trade_observation(row: ShadowTradeInput) -> ShadowTradeObservation:
    market_id = _identifier(row.market_id)
    token_id = _identifier(row.token_id)
    family = _text(row.family)
    trade_side = _normalized_trade_side(row.trade_side)
    reference_price = _valid_reference_price(row.reference_price)
    requested_notional = _non_negative_float(row.requested_notional)
    structural_notional = _positive_float(row.structural_pair_recommended_notional)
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
        )

    executable_edge_bps = _finite_float(row.structural_pair_executable_edge_bps)
    return ShadowTradeObservation(
        cycle_id=_safe_int(row.cycle_id),
        candidate_key=_text(row.candidate_key),
        market_id=market_id,
        token_id=token_id,
        family=family,
        trade_side=trade_side,
        observation_status="observed",
        entry_price=reference_price,
        simulated_fill_price=reference_price,
        requested_notional=requested_notional,
        executable_notional=requested_notional,
        fee_notional=0.0,
        spread_slippage_bps=0.0,
        executable_edge_bps=executable_edge_bps,
        net_entry_edge_bps=executable_edge_bps,
        blocked_reasons=(),
    )


def _json_float(value: object) -> float:
    return _finite_float(value)


def _json_optional_float(value: float | None) -> float | None:
    if value is None:
        return None
    return _json_float(value)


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
        spread_slippage_bps=_finite_float(row.get("spread_slippage_bps", 0.0)),
        executable_edge_bps=_finite_float(row.get("executable_edge_bps", 0.0)),
        net_entry_edge_bps=_finite_float(row.get("net_entry_edge_bps", 0.0)),
        blocked_reasons=_tuple_texts(row.get("blocked_reasons", ())),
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

    return ShadowTradeInput(
        cycle_id=_safe_int(entry.cycle_id),
        candidate_key=build_shadow_candidate_key(
            family=family,
            market_id=market_id,
            token_id=token_id,
            trade_side=trade_side,
            hypothesis_id=hypothesis_id,
        ),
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
        structural_pair_id=_text(entry.structural_pair_id),
        structural_pair_executable_edge_bps=_finite_float(entry.structural_pair_executable_edge_bps),
        structural_pair_recommended_notional=structural_notional,
        structural_leg_fill_assumptions=_text(entry.structural_leg_fill_assumptions),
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
