from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

RegimeState = Literal["ok", "monitor", "halt"]


@dataclass(slots=True, frozen=True)
class RegimeInputs:
    volatility: float
    spread_bps: float
    depth_score: float
    fill_rate: float
    edge_decay_bps: float


@dataclass(slots=True, frozen=True)
class RegimeDecision:
    state: RegimeState
    reasons: tuple[str, ...]
    cooldown_cycles: int = 0


def evaluate_regime_state(inputs: RegimeInputs) -> RegimeDecision:
    hard_reasons: list[str] = []
    soft_reasons: list[str] = []

    if inputs.volatility >= 0.85:
        hard_reasons.append("extreme_volatility")
    elif inputs.volatility >= 0.55:
        soft_reasons.append("high_volatility")

    if inputs.spread_bps >= 120:
        hard_reasons.append("extreme_spread")
    elif inputs.spread_bps >= 70:
        soft_reasons.append("wide_spread")

    if inputs.depth_score <= 0.15:
        hard_reasons.append("liquidity_breakdown")
    elif inputs.depth_score <= 0.45:
        soft_reasons.append("shallow_depth")

    if inputs.fill_rate <= 0.20:
        hard_reasons.append("fill_rate_collapse")
    elif inputs.fill_rate <= 0.60:
        soft_reasons.append("fill_rate_drop")

    if inputs.edge_decay_bps >= 80:
        hard_reasons.append("edge_decay_extreme")
    elif inputs.edge_decay_bps >= 30:
        soft_reasons.append("edge_decay_rising")

    if hard_reasons:
        return RegimeDecision(
            state="halt",
            reasons=tuple(hard_reasons + [r for r in soft_reasons if r not in hard_reasons]),
            cooldown_cycles=max(2, min(5, len(hard_reasons) + 1)),
        )

    if soft_reasons:
        return RegimeDecision(state="monitor", reasons=tuple(soft_reasons), cooldown_cycles=0)

    return RegimeDecision(state="ok", reasons=(), cooldown_cycles=0)
