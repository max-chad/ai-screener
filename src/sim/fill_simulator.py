from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from src.signals.features import MarketFeature


@dataclass(slots=True, frozen=True)
class SimulatedLegFill:
    market_id: str
    action: str
    reference_price: float
    assumed_fill_price: float
    half_spread_bps: float
    slippage_bps: float


@dataclass(slots=True, frozen=True)
class StructuralFillSimulation:
    pair_id: str
    simulated_edge_bps: float = 0.0
    fill_confidence: float = 0.0
    leg_fills: tuple[SimulatedLegFill, ...] = ()


def _safe_float(raw: object, default: float = 0.0) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if value == value and value not in {float("inf"), float("-inf")} else default


def _volume_factor(feature: MarketFeature) -> float:
    volume = max(0.0, _safe_float(feature.volume, 0.0))
    return min(1.0, volume / 10_000.0)


def _leg_slippage_bps(feature: MarketFeature) -> float:
    liquidity = max(0.0, min(1.0, _safe_float(feature.liquidity_score, 0.0)))
    liquidity_penalty = max(0.0, 0.75 - liquidity) * 20.0
    volume_penalty = max(0.0, 1.0 - _volume_factor(feature)) * 10.0
    return round(liquidity_penalty + volume_penalty, 3)


def _simulate_leg_fill(leg: dict[str, str], feature: MarketFeature) -> SimulatedLegFill | None:
    action = str(leg.get("action", "")).strip().lower()
    if action not in {"buy", "sell"}:
        return None
    reference_price = _safe_float(feature.reference_price, 0.0)
    if reference_price <= 0.0:
        return None
    half_spread_bps = max(0.0, _safe_float(feature.spread_bps, 0.0)) / 2.0
    slippage_bps = _leg_slippage_bps(feature)
    total_bps = (half_spread_bps + slippage_bps) / 10_000.0
    assumed_fill_price = reference_price * (1.0 + total_bps) if action == "buy" else reference_price * (1.0 - total_bps)
    return SimulatedLegFill(
        market_id=feature.market_id,
        action=action,
        reference_price=round(reference_price, 6),
        assumed_fill_price=round(assumed_fill_price, 6),
        half_spread_bps=round(half_spread_bps, 3),
        slippage_bps=round(slippage_bps, 3),
    )


def _fill_confidence(leg_fills: tuple[SimulatedLegFill, ...], features_by_market: Mapping[str, MarketFeature]) -> float:
    if not leg_fills:
        return 0.0
    min_liquidity = min(
        max(0.0, min(1.0, _safe_float(features_by_market[leg.market_id].liquidity_score, 0.0)))
        for leg in leg_fills
    )
    min_volume_factor = min(_volume_factor(features_by_market[leg.market_id]) for leg in leg_fills)
    confidence = 0.65 * min_liquidity + 0.35 * min_volume_factor
    return round(max(0.0, min(1.0, confidence)), 3)


def _simulated_edge_bps(trade_template: str, leg_fills: tuple[SimulatedLegFill, ...]) -> float:
    if trade_template in {"sell_rich_buy_cheap", "sell_strict_buy_loose"}:
        sells = [leg for leg in leg_fills if leg.action == "sell"]
        buys = [leg for leg in leg_fills if leg.action == "buy"]
        if len(sells) != 1 or len(buys) != 1:
            return 0.0
        return round(max(0.0, (sells[0].assumed_fill_price - buys[0].assumed_fill_price) * 10_000.0), 3)
    if trade_template == "sell_complementary_bundle":
        sells = [leg for leg in leg_fills if leg.action == "sell"]
        if len(sells) < 2:
            return 0.0
        return round(max(0.0, (sum(leg.assumed_fill_price for leg in sells) - 1.0) * 10_000.0), 3)
    return 0.0


def simulate_structural_pair_fill(
    *,
    pair_id: str,
    trade_template: str,
    leg_plan: tuple[dict[str, str], ...],
    features_by_market: Mapping[str, MarketFeature],
) -> StructuralFillSimulation:
    normalized_pair_id = str(pair_id).strip()
    if not normalized_pair_id or not trade_template or not leg_plan:
        return StructuralFillSimulation(pair_id=normalized_pair_id)

    leg_fills: list[SimulatedLegFill] = []
    for leg in leg_plan:
        market_id = str(leg.get("market_id", "")).strip()
        feature = features_by_market.get(market_id)
        if feature is None:
            return StructuralFillSimulation(pair_id=normalized_pair_id)
        simulated = _simulate_leg_fill(leg, feature)
        if simulated is None:
            return StructuralFillSimulation(pair_id=normalized_pair_id)
        leg_fills.append(simulated)

    frozen_leg_fills = tuple(leg_fills)
    return StructuralFillSimulation(
        pair_id=normalized_pair_id,
        simulated_edge_bps=_simulated_edge_bps(trade_template, frozen_leg_fills),
        fill_confidence=_fill_confidence(frozen_leg_fills, features_by_market),
        leg_fills=frozen_leg_fills,
    )
