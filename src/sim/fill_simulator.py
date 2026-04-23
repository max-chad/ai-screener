from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Mapping

from src.clients.polymarket_constraints import adverse_price_to_tick
from src.signals.features import MarketFeature

_MISSING_FEE_FALLBACK_BPS = 6.0
_DELAY_PENALTY_BPS_PER_SECOND = 0.5
_MAX_DELAY_PENALTY_BPS = 75.0
_MAX_UNWIND_PENALTY_BPS = 250.0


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
    filled_notional: float
    unfilled_notional: float
    levels_consumed: int
    tick_size: float = 0.0
    minimum_order_size: float = 0.0
    fee_rate_bps: float = 0.0
    fee_bps: float = 0.0
    fee_notional: float = 0.0
    fee_source: str = "missing_fallback"
    delay_seconds: float = 0.0
    delay_penalty_bps: float = 0.0
    unwind_penalty_bps: float = 0.0
    residual_unwind_notional: float = 0.0
    size_rounded: float = 0.0


@dataclass(slots=True, frozen=True)
class StructuralFillSimulation:
    pair_id: str
    target_notional: float = 0.0
    executable_notional: float = 0.0
    unfilled_notional: float = 0.0
    fill_ratio: float = 0.0
    partial_fill_status: str = ""
    recommended_notional: float = 0.0
    depth_asymmetry_ratio: float = 0.0
    resize_driver: str = ""
    resize_driver_market_ids: tuple[str, ...] = ()
    stress_leg_market_ids: tuple[str, ...] = ()
    stress_driver_reasons: tuple[str, ...] = ()
    capacity_bottleneck_market_ids: tuple[str, ...] = ()
    depth_capacity_notional: float = 0.0
    depth_utilization: float = 0.0
    effective_spread_bps: float = 0.0
    slippage_reserve_bps: float = 0.0
    fee_burden_bps: float = 0.0
    delay_penalty_bps: float = 0.0
    unwind_penalty_bps: float = 0.0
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

    fallback_depths = [_available_depth_notional_from_feature(feature, action="buy") for feature in features]
    fallback_depths.extend(_available_depth_notional_from_feature(feature, action="sell") for feature in features)
    positive = [depth for depth in fallback_depths if depth > 0.0]
    if not positive:
        return 0.0
    return round(max(10.0, min(50.0, min(positive) * 0.1)), 3)


def _book_levels_for_action(feature: MarketFeature, action: str) -> tuple[tuple[float, float], ...]:
    if action == "buy":
        levels = tuple((max(0.0, _safe_float(price, 0.0)), max(0.0, _safe_float(size, 0.0))) for price, size in getattr(feature, "ask_book_levels", ()))
        return tuple((price, size) for price, size in levels if price > 0.0 and size > 0.0)
    if action == "sell":
        levels = tuple((max(0.0, _safe_float(price, 0.0)), max(0.0, _safe_float(size, 0.0))) for price, size in getattr(feature, "bid_book_levels", ()))
        return tuple((price, size) for price, size in levels if price > 0.0 and size > 0.0)
    return ()


def _book_notional(levels: tuple[tuple[float, float], ...]) -> float:
    return round(sum(price * size for price, size in levels), 6)


def _available_depth_notional_from_feature(feature: MarketFeature, action: str) -> float:
    explicit = 0.0
    if action == "buy":
        explicit = max(0.0, _safe_float(getattr(feature, "ask_depth_notional", 0.0), 0.0))
    elif action == "sell":
        explicit = max(0.0, _safe_float(getattr(feature, "bid_depth_notional", 0.0), 0.0))
    if explicit > 0.0:
        return round(explicit, 6)

    levels = _book_levels_for_action(feature, action)
    if levels:
        return _book_notional(levels)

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


def _execution_bps(reference_price: float, execution_price: float, action: str) -> float:
    if reference_price <= 0.0 or execution_price <= 0.0:
        return 0.0
    if action == "buy":
        return max(0.0, (execution_price - reference_price) / reference_price * 10_000.0)
    if action == "sell":
        return max(0.0, (reference_price - execution_price) / reference_price * 10_000.0)
    return 0.0


def _feature_tick_size(feature: MarketFeature) -> float:
    tick_size = _safe_float(getattr(feature, "minimum_tick_size", 0.0), 0.0)
    if tick_size <= 0.0 or tick_size >= 1.0:
        return 0.0
    return tick_size


def _feature_minimum_order_size(feature: MarketFeature) -> float:
    return max(0.0, _safe_float(getattr(feature, "minimum_order_size", 0.0), 0.0))


def _feature_delay_seconds(feature: MarketFeature) -> float:
    return max(0.0, _safe_float(getattr(feature, "seconds_delay", 0.0), 0.0))


def _round_fill_price_for_tick(price: float, tick_size: float, action: str) -> float:
    if tick_size <= 0.0:
        return price
    try:
        return adverse_price_to_tick(price, tick_size, action)
    except ValueError:
        return price


def _order_size_for_notional(notional: float, price: float) -> float:
    if price <= 0.0:
        return 0.0
    return max(0.0, notional / price)


def _fee_terms(feature: MarketFeature, *, price: float, notional: float) -> tuple[float, float, float, str]:
    raw_fee_rate_bps = getattr(feature, "taker_base_fee", None)
    if raw_fee_rate_bps is None:
        fee_bps = _MISSING_FEE_FALLBACK_BPS
        return 0.0, fee_bps, round(notional * fee_bps / 10_000.0, 6), "missing_fallback"

    fee_rate_bps = max(0.0, _safe_float(raw_fee_rate_bps, 0.0))
    if fee_rate_bps <= 0.0 or price <= 0.0:
        return fee_rate_bps, 0.0, 0.0, "market_info"

    fee_bps = fee_rate_bps * max(0.0, 1.0 - price)
    fee_notional = notional * fee_bps / 10_000.0
    return round(fee_rate_bps, 6), round(fee_bps, 3), round(fee_notional, 6), "market_info"


def _delay_penalty_bps(feature: MarketFeature) -> float:
    delay_seconds = _feature_delay_seconds(feature)
    if delay_seconds <= 0.0:
        return 0.0
    return round(min(_MAX_DELAY_PENALTY_BPS, delay_seconds * _DELAY_PENALTY_BPS_PER_SECOND), 3)


def _simulate_book_execution(
    *,
    levels: tuple[tuple[float, float], ...],
    target_notional: float,
) -> tuple[float, float, float, int]:
    remaining = max(0.0, target_notional)
    spent_or_received = 0.0
    quantity = 0.0
    levels_consumed = 0
    for price, size in levels:
        level_notional = price * size
        take_notional = min(remaining, level_notional)
        if take_notional <= 0.0:
            continue
        quantity += take_notional / price
        spent_or_received += take_notional
        remaining -= take_notional
        levels_consumed += 1
        if remaining <= 1e-9:
            break
    if quantity <= 0.0:
        return 0.0, 0.0, max(0.0, target_notional), 0
    vwap_price = spent_or_received / quantity
    return round(vwap_price, 6), round(spent_or_received, 6), round(max(0.0, remaining), 6), levels_consumed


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
    tick_size = _feature_tick_size(feature)
    minimum_order_size = _feature_minimum_order_size(feature)
    delay_seconds = _feature_delay_seconds(feature)
    delay_penalty_bps = _delay_penalty_bps(feature)
    available_depth_notional = _available_depth_notional_from_feature(feature, action)
    depth_utilization = float("inf") if available_depth_notional <= 0.0 else round(target_notional / available_depth_notional, 6)
    levels = _book_levels_for_action(feature, action)

    if levels:
        best_price = _round_fill_price_for_tick(levels[0][0], tick_size, action)
        raw_assumed_fill_price, raw_filled_notional, raw_unfilled_notional, levels_consumed = _simulate_book_execution(
            levels=levels,
            target_notional=target_notional,
        )
        if raw_filled_notional <= 0.0:
            return None
        assumed_fill_price = _round_fill_price_for_tick(raw_assumed_fill_price, tick_size, action)
        size_rounded = round(_order_size_for_notional(target_notional, assumed_fill_price), 6)
        if minimum_order_size > 0.0 and size_rounded + 1e-9 < minimum_order_size:
            fee_rate_bps, fee_bps, fee_notional, fee_source = _fee_terms(
                feature,
                price=assumed_fill_price,
                notional=0.0,
            )
            return SimulatedLegFill(
                market_id=feature.market_id,
                action=action,
                reference_price=round(reference_price, 6),
                assumed_fill_price=round(assumed_fill_price, 6),
                half_spread_bps=round(half_spread_bps, 3),
                effective_spread_bps=round(_execution_bps(reference_price, best_price, action), 3),
                slippage_bps=0.0,
                depth_penalty_bps=0.0,
                available_depth_notional=round(available_depth_notional, 6),
                target_notional=round(target_notional, 3),
                depth_utilization=round(depth_utilization, 6) if math.isfinite(depth_utilization) else float("inf"),
                filled_notional=0.0,
                unfilled_notional=round(target_notional, 6),
                levels_consumed=0,
                tick_size=round(tick_size, 12),
                minimum_order_size=round(minimum_order_size, 6),
                fee_rate_bps=fee_rate_bps,
                fee_bps=fee_bps,
                fee_notional=fee_notional,
                fee_source=fee_source,
                delay_seconds=round(delay_seconds, 3),
                delay_penalty_bps=delay_penalty_bps,
                size_rounded=size_rounded,
            )
        effective_spread_bps = round(_execution_bps(reference_price, best_price, action), 3)
        total_execution_bps = round(_execution_bps(reference_price, assumed_fill_price, action), 3)
        depth_penalty_bps = round(max(0.0, total_execution_bps - effective_spread_bps), 3)
        slippage_bps = depth_penalty_bps
        fee_rate_bps, fee_bps, fee_notional, fee_source = _fee_terms(
            feature,
            price=assumed_fill_price,
            notional=raw_filled_notional,
        )
        return SimulatedLegFill(
            market_id=feature.market_id,
            action=action,
            reference_price=round(reference_price, 6),
            assumed_fill_price=round(assumed_fill_price, 6),
            half_spread_bps=round(half_spread_bps, 3),
            effective_spread_bps=effective_spread_bps,
            slippage_bps=slippage_bps,
            depth_penalty_bps=depth_penalty_bps,
            available_depth_notional=round(available_depth_notional, 6),
            target_notional=round(target_notional, 3),
            depth_utilization=round(depth_utilization, 6) if math.isfinite(depth_utilization) else float("inf"),
            filled_notional=round(raw_filled_notional, 6),
            unfilled_notional=round(raw_unfilled_notional, 6),
            levels_consumed=levels_consumed,
            tick_size=round(tick_size, 12),
            minimum_order_size=round(minimum_order_size, 6),
            fee_rate_bps=fee_rate_bps,
            fee_bps=fee_bps,
            fee_notional=fee_notional,
            fee_source=fee_source,
            delay_seconds=round(delay_seconds, 3),
            delay_penalty_bps=delay_penalty_bps,
            size_rounded=size_rounded,
        )

    slippage_bps, depth_utilization, depth_penalty_bps = _leg_slippage_bps(
        feature=feature,
        available_depth_notional=available_depth_notional,
        target_notional=target_notional,
    )
    total_bps = (half_spread_bps + slippage_bps) / 10_000.0
    raw_assumed_fill_price = reference_price * (1.0 + total_bps) if action == "buy" else reference_price * (1.0 - total_bps)
    assumed_fill_price = _round_fill_price_for_tick(raw_assumed_fill_price, tick_size, action)
    total_execution_bps = _execution_bps(reference_price, assumed_fill_price, action)
    slippage_bps = round(max(0.0, total_execution_bps - half_spread_bps), 3)
    depth_penalty_bps = round(max(depth_penalty_bps, slippage_bps), 3)
    size_rounded = round(_order_size_for_notional(target_notional, assumed_fill_price), 6)
    filled_notional = round(min(target_notional, available_depth_notional) if available_depth_notional > 0.0 else 0.0, 6)
    if minimum_order_size > 0.0 and size_rounded + 1e-9 < minimum_order_size:
        filled_notional = 0.0
    unfilled_notional = round(max(0.0, target_notional - filled_notional), 6)
    fee_rate_bps, fee_bps, fee_notional, fee_source = _fee_terms(
        feature,
        price=assumed_fill_price,
        notional=filled_notional,
    )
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
        filled_notional=filled_notional,
        unfilled_notional=unfilled_notional,
        levels_consumed=0,
        tick_size=round(tick_size, 12),
        minimum_order_size=round(minimum_order_size, 6),
        fee_rate_bps=fee_rate_bps,
        fee_bps=fee_bps,
        fee_notional=fee_notional,
        fee_source=fee_source,
        delay_seconds=round(delay_seconds, 3),
        delay_penalty_bps=delay_penalty_bps,
        size_rounded=size_rounded,
    )


def _opposite_action(action: str) -> str:
    return "sell" if action == "buy" else "buy"


def _estimate_unwind_penalty_bps(
    *,
    feature: MarketFeature,
    leg: SimulatedLegFill,
    residual_notional: float,
) -> float:
    if residual_notional <= 0.0 or leg.assumed_fill_price <= 0.0:
        return 0.0
    opposite_action = _opposite_action(leg.action)
    levels = _book_levels_for_action(feature, opposite_action)
    if levels:
        unwind_price, filled_notional, unfilled_notional, _levels_consumed = _simulate_book_execution(
            levels=levels,
            target_notional=residual_notional,
        )
        if filled_notional > 0.0 and unwind_price > 0.0:
            market_penalty = _execution_bps(leg.assumed_fill_price, unwind_price, opposite_action)
            shortfall_penalty = (
                min(1.0, unfilled_notional / residual_notional) * 75.0
                if residual_notional > 0.0
                else 0.0
            )
            return round(min(_MAX_UNWIND_PENALTY_BPS, market_penalty + shortfall_penalty), 3)
    residual_ratio = min(1.0, residual_notional / leg.target_notional) if leg.target_notional > 0.0 else 1.0
    return round(min(_MAX_UNWIND_PENALTY_BPS, 25.0 + residual_ratio * 75.0), 3)


def _apply_residual_unwind_penalties(
    *,
    leg_fills: tuple[SimulatedLegFill, ...],
    features_by_market: Mapping[str, MarketFeature],
    executable_notional: float,
) -> tuple[SimulatedLegFill, ...]:
    updated: list[SimulatedLegFill] = []
    for leg in leg_fills:
        residual_notional = round(max(0.0, leg.filled_notional - executable_notional), 6)
        if residual_notional <= 1e-9:
            updated.append(leg)
            continue
        feature = features_by_market.get(leg.market_id)
        if feature is None:
            updated.append(
                replace(
                    leg,
                    residual_unwind_notional=residual_notional,
                    unwind_penalty_bps=_MAX_UNWIND_PENALTY_BPS,
                )
            )
            continue
        updated.append(
            replace(
                leg,
                residual_unwind_notional=residual_notional,
                unwind_penalty_bps=_estimate_unwind_penalty_bps(
                    feature=feature,
                    leg=leg,
                    residual_notional=residual_notional,
                ),
            )
        )
    return tuple(updated)


def _fill_confidence(leg_fills: tuple[SimulatedLegFill, ...], features_by_market: Mapping[str, MarketFeature]) -> float:
    if not leg_fills:
        return 0.0
    min_liquidity = min(
        max(0.0, min(1.0, _safe_float(features_by_market[leg.market_id].liquidity_score, 0.0)))
        for leg in leg_fills
    )
    min_volume_factor = min(_volume_factor(features_by_market[leg.market_id]) for leg in leg_fills)
    min_fill_ratio = min(
        1.0 if leg.target_notional <= 0.0 else min(1.0, leg.filled_notional / leg.target_notional)
        for leg in leg_fills
    )
    confidence = 0.5 * min_liquidity + 0.2 * min_volume_factor + 0.3 * min_fill_ratio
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


def _recommended_pair_notional(
    *,
    target_notional: float,
    executable_notional: float,
    depth_capacity_notional: float,
    depth_utilization: float,
    partial_fill_status: str,
    trade_template: str,
    leg_count: int,
    depth_asymmetry_ratio: float,
) -> float:
    if target_notional <= 0.0 or executable_notional <= 0.0:
        return 0.0
    if partial_fill_status == "blocked":
        return 0.0
    if partial_fill_status == "clipped":
        return round(executable_notional, 3)
    recommended = target_notional
    if depth_capacity_notional > 0.0 and math.isfinite(depth_utilization) and depth_utilization > 0.85:
        recommended = min(target_notional, depth_capacity_notional * 0.85)
    is_bundle = trade_template == "sell_complementary_bundle" or leg_count > 2
    if is_bundle and recommended > 0.0 and depth_asymmetry_ratio >= 2.0 and math.isfinite(depth_utilization) and depth_utilization >= 0.6:
        recommended = min(recommended, recommended * 0.85)
    return round(recommended, 3)


def _depth_asymmetry_ratio(leg_fills: tuple[SimulatedLegFill, ...]) -> float:
    positive_depths = [leg.available_depth_notional for leg in leg_fills if leg.available_depth_notional > 0.0]
    if not positive_depths:
        return 0.0
    if len(positive_depths) == 1:
        return 1.0
    return round(max(positive_depths) / min(positive_depths), 6)


def _resize_driver(
    *,
    partial_fill_status: str,
    recommended_notional: float,
    target_notional: float,
    trade_template: str,
    leg_count: int,
    depth_asymmetry_ratio: float,
    depth_utilization: float,
) -> str:
    if partial_fill_status == "blocked":
        return "blocked_no_capacity"
    if partial_fill_status == "clipped":
        return "hard_clip_to_bottleneck"
    if recommended_notional + 1e-6 < target_notional:
        is_bundle = trade_template == "sell_complementary_bundle" or leg_count > 2
        if is_bundle and depth_asymmetry_ratio >= 2.0 and math.isfinite(depth_utilization) and depth_utilization >= 0.6:
            return "asymmetric_bundle_buffer"
        return "utilization_buffer"
    return "none"


def _resize_driver_market_ids(
    *,
    leg_fills: tuple[SimulatedLegFill, ...],
    depth_capacity_notional: float,
    capacity_bottleneck_market_ids: tuple[str, ...],
    resize_driver: str,
) -> tuple[str, ...]:
    if resize_driver in {"blocked_no_capacity", "hard_clip_to_bottleneck"}:
        return capacity_bottleneck_market_ids
    if resize_driver == "none" or depth_capacity_notional <= 0.0:
        return ()
    threshold = depth_capacity_notional * 1.15
    return tuple(
        sorted(
            {
                leg.market_id
                for leg in leg_fills
                if leg.available_depth_notional <= threshold + 1e-9
            }
        )
    )



def _stress_leg_market_ids(
    *,
    resize_driver_market_ids: tuple[str, ...],
    capacity_bottleneck_market_ids: tuple[str, ...],
) -> tuple[str, ...]:
    return tuple(sorted({*resize_driver_market_ids, *capacity_bottleneck_market_ids}))


def _stress_driver_reasons(
    *,
    partial_fill_status: str,
    resize_driver: str,
    depth_asymmetry_ratio: float,
    depth_utilization: float,
    unwind_penalty_bps: float = 0.0,
) -> tuple[str, ...]:
    reasons: list[str] = []
    if partial_fill_status == "blocked":
        reasons.append("capacity_blocked")
    elif partial_fill_status == "clipped":
        reasons.append("capacity_clipped")

    resize_reason = {
        "blocked_no_capacity": "resize_blocked_no_capacity",
        "hard_clip_to_bottleneck": "resize_hard_clip_to_bottleneck",
        "utilization_buffer": "resize_utilization_buffer",
        "asymmetric_bundle_buffer": "resize_asymmetric_bundle_buffer",
    }.get(resize_driver, "")
    if resize_reason:
        reasons.append(resize_reason)

    if depth_asymmetry_ratio >= 2.0:
        reasons.append("depth_asymmetry")

    if unwind_penalty_bps > 0.0:
        reasons.append("residual_unwind_penalty")

    if math.isfinite(depth_utilization):
        if depth_utilization > 1.0:
            reasons.append("depth_utilization_exceeded")
        elif depth_utilization >= 0.6:
            reasons.append("depth_utilization_buffered")
        elif depth_utilization > 0.45:
            reasons.append("depth_utilization_thin")

    return tuple(dict.fromkeys(reasons))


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
    depth_asymmetry_ratio = _depth_asymmetry_ratio(frozen_leg_fills)
    executable_notional = round(min((leg.filled_notional for leg in frozen_leg_fills), default=0.0), 6)
    unfilled_notional = round(max(0.0, resolved_target_notional - executable_notional), 6)
    fill_ratio = round(min(1.0, executable_notional / resolved_target_notional), 6) if resolved_target_notional > 0.0 else 0.0
    if executable_notional <= 0.0:
        partial_fill_status = "blocked"
    elif unfilled_notional > 1e-6:
        partial_fill_status = "clipped"
    else:
        partial_fill_status = "full"
    frozen_leg_fills = _apply_residual_unwind_penalties(
        leg_fills=frozen_leg_fills,
        features_by_market=features_by_market,
        executable_notional=executable_notional,
    )
    recommended_notional = _recommended_pair_notional(
        target_notional=resolved_target_notional,
        executable_notional=executable_notional,
        depth_capacity_notional=depth_capacity_notional,
        depth_utilization=depth_utilization,
        partial_fill_status=partial_fill_status,
        trade_template=trade_template,
        leg_count=len(frozen_leg_fills),
        depth_asymmetry_ratio=depth_asymmetry_ratio,
    )
    capacity_bottleneck_market_ids = (
        tuple(
            sorted(
                {
                    leg.market_id
                    for leg in frozen_leg_fills
                    if abs(leg.filled_notional - executable_notional) <= 0.01
                }
            )
        )
        if partial_fill_status != "full"
        else ()
    )
    resize_driver = _resize_driver(
        partial_fill_status=partial_fill_status,
        recommended_notional=recommended_notional,
        target_notional=resolved_target_notional,
        trade_template=trade_template,
        leg_count=len(frozen_leg_fills),
        depth_asymmetry_ratio=depth_asymmetry_ratio,
        depth_utilization=depth_utilization,
    )
    resize_driver_market_ids = _resize_driver_market_ids(
        leg_fills=frozen_leg_fills,
        depth_capacity_notional=depth_capacity_notional,
        capacity_bottleneck_market_ids=capacity_bottleneck_market_ids,
        resize_driver=resize_driver,
    )
    stress_leg_market_ids = _stress_leg_market_ids(
        resize_driver_market_ids=resize_driver_market_ids,
        capacity_bottleneck_market_ids=capacity_bottleneck_market_ids,
    )
    stress_driver_reasons = _stress_driver_reasons(
        partial_fill_status=partial_fill_status,
        resize_driver=resize_driver,
        depth_asymmetry_ratio=depth_asymmetry_ratio,
        depth_utilization=depth_utilization,
        unwind_penalty_bps=sum(leg.unwind_penalty_bps for leg in frozen_leg_fills),
    )
    effective_spread_bps = round(sum(leg.effective_spread_bps for leg in frozen_leg_fills), 3)
    fee_burden_bps = round(sum(leg.fee_bps for leg in frozen_leg_fills), 3)
    delay_penalty_bps = round(sum(leg.delay_penalty_bps for leg in frozen_leg_fills), 3)
    unwind_penalty_bps = round(sum(leg.unwind_penalty_bps for leg in frozen_leg_fills), 3)
    slippage_reserve_bps = round(
        sum(leg.slippage_bps + leg.delay_penalty_bps + leg.unwind_penalty_bps for leg in frozen_leg_fills),
        3,
    )
    return StructuralFillSimulation(
        pair_id=normalized_pair_id,
        target_notional=round(resolved_target_notional, 3),
        executable_notional=executable_notional,
        unfilled_notional=unfilled_notional,
        fill_ratio=fill_ratio,
        partial_fill_status=partial_fill_status,
        recommended_notional=recommended_notional,
        depth_asymmetry_ratio=depth_asymmetry_ratio,
        resize_driver=resize_driver,
        resize_driver_market_ids=resize_driver_market_ids,
        stress_leg_market_ids=stress_leg_market_ids,
        stress_driver_reasons=stress_driver_reasons,
        capacity_bottleneck_market_ids=capacity_bottleneck_market_ids,
        depth_capacity_notional=round(depth_capacity_notional, 6),
        depth_utilization=round(depth_utilization, 6) if math.isfinite(depth_utilization) else float("inf"),
        effective_spread_bps=effective_spread_bps,
        slippage_reserve_bps=slippage_reserve_bps,
        fee_burden_bps=fee_burden_bps,
        delay_penalty_bps=delay_penalty_bps,
        unwind_penalty_bps=unwind_penalty_bps,
        simulated_edge_bps=_simulated_edge_bps(trade_template, frozen_leg_fills),
        fill_confidence=_fill_confidence(frozen_leg_fills, features_by_market),
        leg_fills=frozen_leg_fills,
    )
