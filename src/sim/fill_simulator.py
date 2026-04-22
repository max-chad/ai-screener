from __future__ import annotations

import math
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
    effective_spread_bps: float
    slippage_bps: float
    depth_penalty_bps: float
    available_depth_notional: float
    target_notional: float
    depth_utilization: float


@dataclass(slots=True, frozen=True)
class StructuralFillSimulation:
    pair_id: str
    target_notional: float = 0.0
    depth_capacity_notional: float = 0.0
    depth_utilization: float = 0.0
    effective_spread_bps: float = 0.0
    slippage_reserve_bps: float = 0.0
    simulated_edge_bps: float = 0.0
    fill_confidence: float = 0.0
    leg_fills: tuple[SimulatedLegFill, ...] = ()


def _safe_float(raw: object, default: float = 0.0) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if value == value and value not in {float("inf"), float("-inf")} else default


def _clamp(value: float, low: float, high: float) -> float:
    return min(high, max(low, value))


def _volume_factor(feature: MarketFeature) -> float:
    volume = max(0.0, _safe_float(feature.volume, 0.0))
    return min(1.0, volume / 10_000.0)


def _suggest_target_notional(features: tuple[MarketFeature, ...]) -> float:
    if not features:
        return 0.0
    volumes = [max(0.0, _safe_float(feature.volume, 0.0)) for feature in features]
    min_volume = min(volumes) if volumes else 0.0
    if min_volume > 0.0:
        return round(max(10.0, min(50.0, min_volume * 0.0025)), 3)

    fallback_depths: list[float] = []
    for feature in features:
        total_depth = max(0.0, _safe_float(getattr(feature, "book_depth_notional", 0.0), 0.0))
        if total_depth <= 0.0:
            total_depth = max(0.0, min(1.0, _safe_float(feature.liquidity_score, 0.0))) * 1_000.0
        if total_depth > 0.0:
            fallback_depths.append(total_depth)
    if not fallback_depths:
        return 0.0
    min_depth = min(fallback_depths)
    return round(max(10.0, min(50.0, min_depth * 0.1)), 3)


def _available_depth_notional(feature: MarketFeature, action: str) -> float:
    explicit = 0.0
    if action == "buy":
        explicit = max(0.0, _safe_float(getattr(feature, "ask_depth_notional", 0.0), 0.0))
    elif action == "sell":
        explicit = max(0.0, _safe_float(getattr(feature, "bid_depth_notional", 0.0), 0.0))
    if explicit > 0.0:
        return round(explicit, 6)

    total_depth = max(0.0, _safe_float(getattr(feature, "book_depth_notional", 0.0), 0.0))
    if total_depth <= 0.0:
        total_depth = max(0.0, min(1.0, _safe_float(feature.liquidity_score, 0.0))) * 1_000.0
    if total_depth <= 0.0:
        return 0.0

    imbalance = _clamp(_safe_float(feature.orderbook_imbalance_ratio, 0.0), -1.0, 1.0)
    bid_share = _clamp(0.5 + 0.5 * imbalance, 0.05, 0.95)
    ask_share = _clamp(1.0 - bid_share, 0.05, 0.95)
    share = ask_share if action == "buy" else bid_share
    return round(total_depth * share, 6)


def _leg_slippage_bps(
    *,
    feature: MarketFeature,
    available_depth_notional: float,
    target_notional: float,
) -> tuple[float, float, float]:
    liquidity = max(0.0, min(1.0, _safe_float(feature.liquidity_score, 0.0)))
    liquidity_penalty = max(0.0, 0.75 - liquidity) * 20.0
    volume_penalty = max(0.0, 1.0 - _volume_factor(feature)) * 10.0
    if target_notional <= 0.0:
        return round(liquidity_penalty + volume_penalty, 3), 0.0, 0.0
    if available_depth_notional <= 0.0:
        depth_utilization = float("inf")
        depth_penalty = 60.0
    else:
        depth_utilization = target_notional / available_depth_notional
        depth_penalty = max(0.0, depth_utilization - 0.25) * 40.0
    slippage_bps = liquidity_penalty + volume_penalty + depth_penalty
    return round(slippage_bps, 3), round(depth_utilization, 6), round(depth_penalty, 3)


def _simulate_leg_fill(
    *,
    leg: dict[str, str],
    feature: MarketFeature,
    target_notional: float,
) -> SimulatedLegFill | None:
    action = str(leg.get("action", "")).strip().lower()
    if action not in {"buy", "sell"}:
        return None
    reference_price = _safe_float(feature.reference_price, 0.0)
    if reference_price <= 0.0:
        return None
    half_spread_bps = max(0.0, _safe_float(feature.spread_bps, 0.0)) / 2.0
    available_depth_notional = _available_depth_notional(feature, action)
    slippage_bps, depth_utilization, depth_penalty_bps = _leg_slippage_bps(
        feature=feature,
        available_depth_notional=available_depth_notional,
        target_notional=target_notional,
    )
    total_bps = (half_spread_bps + slippage_bps) / 10_000.0
    assumed_fill_price = reference_price * (1.0 + total_bps) if action == "buy" else reference_price * (1.0 - total_bps)
    return SimulatedLegFill(
        market_id=feature.market_id,
        action=action,
        reference_price=round(reference_price, 6),
        assumed_fill_price=round(assumed_fill_price, 6),
        half_spread_bps=round(half_spread_bps, 3),
        effective_spread_bps=round(half_spread_bps, 3),
        slippage_bps=round(slippage_bps, 3),
        depth_penalty_bps=round(depth_penalty_bps, 3),
        available_depth_notional=round(available_depth_notional, 6),
        target_notional=round(target_notional, 3),
        depth_utilization=round(depth_utilization, 6) if math.isfinite(depth_utilization) else float("inf"),
    )


def _fill_confidence(leg_fills: tuple[SimulatedLegFill, ...], features_by_market: Mapping[str, MarketFeature]) -> float:
    if not leg_fills:
        return 0.0
    min_liquidity = min(
        max(0.0, min(1.0, _safe_float(features_by_market[leg.market_id].liquidity_score, 0.0)))
        for leg in leg_fills
    )
    min_volume_factor = min(_volume_factor(features_by_market[leg.market_id]) for leg in leg_fills)
    min_capacity_factor = min(
        1.0 if leg.target_notional <= 0.0 else min(1.0, leg.available_depth_notional / leg.target_notional)
        for leg in leg_fills
    )
    confidence = 0.5 * min_liquidity + 0.2 * min_volume_factor + 0.3 * min_capacity_factor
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
    target_notional: float | None = None,
) -> StructuralFillSimulation:
    normalized_pair_id = str(pair_id).strip()
    if not normalized_pair_id or not trade_template or not leg_plan:
        return StructuralFillSimulation(pair_id=normalized_pair_id)

    features: list[MarketFeature] = []
    for leg in leg_plan:
        market_id = str(leg.get("market_id", "")).strip()
        feature = features_by_market.get(market_id)
        if feature is None:
            return StructuralFillSimulation(pair_id=normalized_pair_id)
        features.append(feature)

    resolved_target_notional = max(0.0, _safe_float(target_notional, 0.0)) or _suggest_target_notional(tuple(features))
    if resolved_target_notional <= 0.0:
        return StructuralFillSimulation(pair_id=normalized_pair_id)

    leg_fills: list[SimulatedLegFill] = []
    for leg, feature in zip(leg_plan, features, strict=True):
        simulated = _simulate_leg_fill(leg=leg, feature=feature, target_notional=resolved_target_notional)
        if simulated is None:
            return StructuralFillSimulation(pair_id=normalized_pair_id)
        leg_fills.append(simulated)

    frozen_leg_fills = tuple(leg_fills)
    finite_utilizations = [leg.depth_utilization for leg in frozen_leg_fills if math.isfinite(leg.depth_utilization)]
    depth_utilization = max(finite_utilizations, default=float("inf"))
    depth_capacity_notional = min((leg.available_depth_notional for leg in frozen_leg_fills), default=0.0)
    effective_spread_bps = round(sum(leg.effective_spread_bps for leg in frozen_leg_fills), 3)
    slippage_reserve_bps = round(sum(leg.slippage_bps for leg in frozen_leg_fills), 3)
    return StructuralFillSimulation(
        pair_id=normalized_pair_id,
        target_notional=round(resolved_target_notional, 3),
        depth_capacity_notional=round(depth_capacity_notional, 6),
        depth_utilization=round(depth_utilization, 6) if math.isfinite(depth_utilization) else float("inf"),
        effective_spread_bps=effective_spread_bps,
        slippage_reserve_bps=slippage_reserve_bps,
        simulated_edge_bps=_simulated_edge_bps(trade_template, frozen_leg_fills),
        fill_confidence=_fill_confidence(frozen_leg_fills, features_by_market),
        leg_fills=frozen_leg_fills,
    )
