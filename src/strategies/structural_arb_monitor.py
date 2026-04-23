from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from src.signals.features import MarketFeature
from src.sim.fill_simulator import SimulatedLegFill, simulate_structural_pair_fill


@dataclass(slots=True, frozen=True)
class StructuralArbAssessment:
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
    displayed_edge_bps: float = 0.0
    effective_spread_bps: float = 0.0
    slippage_reserve_bps: float = 0.0
    fee_floor_bps: float = 0.0
    executable_edge_bps: float = 0.0
    recommended_edge_bps: float = 0.0
    simulated_edge_bps: float = 0.0
    fill_confidence: float = 0.0
    notional_hint: float = 0.0
    viability_status: str = ""
    viability_reasons: tuple[str, ...] = ()
    leg_fill_assumptions: tuple[dict[str, object], ...] = ()


@dataclass(slots=True, frozen=True)
class StructuralArbComparison:
    mode: str = ""
    reference_market_ids: tuple[str, ...] = ()
    reference_leg_count: int = 0
    reference_partial_fill_status: str = ""
    reference_viability_status: str = ""
    reference_score: float = 0.0
    reference_recommended_notional: float = 0.0
    reference_recommended_edge_bps: float = 0.0
    score_delta: float = 0.0
    recommended_notional_delta: float = 0.0
    recommended_edge_bps_delta: float = 0.0
    degraded_market_ids: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()
    reference_stress_leg_market_ids: tuple[str, ...] = ()
    reference_stress_driver_reasons: tuple[str, ...] = ()


def _safe_float(raw: object, default: float = 0.0) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if value == value and value not in {float("inf"), float("-inf")} else default


def _serialize_leg_fill(leg: SimulatedLegFill) -> dict[str, object]:
    return {
        "market_id": leg.market_id,
        "action": leg.action,
        "reference_price": leg.reference_price,
        "assumed_fill_price": leg.assumed_fill_price,
        "half_spread_bps": leg.half_spread_bps,
        "effective_spread_bps": leg.effective_spread_bps,
        "slippage_bps": leg.slippage_bps,
        "depth_penalty_bps": leg.depth_penalty_bps,
        "available_depth_notional": leg.available_depth_notional,
        "target_notional": leg.target_notional,
        "depth_utilization": leg.depth_utilization,
        "filled_notional": leg.filled_notional,
        "unfilled_notional": leg.unfilled_notional,
        "levels_consumed": leg.levels_consumed,
        "tick_size": leg.tick_size,
        "minimum_order_size": leg.minimum_order_size,
        "fee_rate_bps": leg.fee_rate_bps,
        "fee_bps": leg.fee_bps,
        "fee_notional": leg.fee_notional,
        "fee_source": leg.fee_source,
        "delay_seconds": leg.delay_seconds,
        "delay_penalty_bps": leg.delay_penalty_bps,
        "unwind_penalty_bps": leg.unwind_penalty_bps,
        "residual_unwind_notional": leg.residual_unwind_notional,
        "size_rounded": leg.size_rounded,
    }


def _execution_edge_bps(*, displayed_edge_bps: float, effective_spread_bps: float, slippage_reserve_bps: float, fee_floor_bps: float) -> float:
    return round(
        max(
            0.0,
            _safe_float(displayed_edge_bps, 0.0) - effective_spread_bps - slippage_reserve_bps - fee_floor_bps,
        ),
        3,
    )



def _viability_rank(status: str) -> int:
    normalized = str(status).strip().lower()
    if normalized == "viable":
        return 2
    if normalized == "thin":
        return 1
    return 0



def _partial_fill_rank(status: str) -> int:
    normalized = str(status).strip().lower()
    if normalized == "full":
        return 2
    if normalized == "clipped":
        return 1
    return 0



def compare_structural_assessments(
    *,
    selected_market_ids: tuple[str, ...],
    selected_score: float,
    selected: StructuralArbAssessment,
    reference_market_ids: tuple[str, ...],
    reference_score: float,
    reference: StructuralArbAssessment,
) -> StructuralArbComparison:
    normalized_selected_market_ids = tuple(sorted(str(token).strip() for token in selected_market_ids if str(token).strip()))
    normalized_reference_market_ids = tuple(sorted(str(token).strip() for token in reference_market_ids if str(token).strip()))
    if (
        not normalized_selected_market_ids
        or not normalized_reference_market_ids
        or normalized_selected_market_ids == normalized_reference_market_ids
        or len(normalized_reference_market_ids) <= len(normalized_selected_market_ids)
    ):
        return StructuralArbComparison()

    reasons: list[str] = []
    if selected.recommended_notional > reference.recommended_notional + 0.01:
        reasons.append("selected_subset_preserves_notional")
    if selected.recommended_edge_bps > reference.recommended_edge_bps + 0.01:
        reasons.append("selected_subset_preserves_edge")
    if _viability_rank(selected.viability_status) > _viability_rank(reference.viability_status):
        reasons.append("selected_subset_improves_viability")
    if _partial_fill_rank(selected.partial_fill_status) > _partial_fill_rank(reference.partial_fill_status):
        reasons.append("full_bundle_partial_fill_worse")
    if reference.resize_driver == "asymmetric_bundle_buffer":
        reasons.append("full_bundle_asymmetric_depth_stress")
    if reference.depth_asymmetry_ratio > selected.depth_asymmetry_ratio + 0.01:
        reasons.append("full_bundle_depth_more_asymmetric")

    degraded_market_ids = tuple(
        sorted(
            {
                *(market_id for market_id in normalized_reference_market_ids if market_id not in normalized_selected_market_ids),
                *reference.stress_leg_market_ids,
                *reference.capacity_bottleneck_market_ids,
                *reference.resize_driver_market_ids,
            }
        )
    )
    return StructuralArbComparison(
        mode="selected_subset_vs_full_bundle",
        reference_market_ids=normalized_reference_market_ids,
        reference_leg_count=len(normalized_reference_market_ids),
        reference_partial_fill_status=reference.partial_fill_status,
        reference_viability_status=reference.viability_status,
        reference_score=round(_safe_float(reference_score, 0.0), 3),
        reference_recommended_notional=round(reference.recommended_notional, 3),
        reference_recommended_edge_bps=round(reference.recommended_edge_bps, 3),
        score_delta=round(_safe_float(selected_score, 0.0) - _safe_float(reference_score, 0.0), 3),
        recommended_notional_delta=round(selected.recommended_notional - reference.recommended_notional, 3),
        recommended_edge_bps_delta=round(selected.recommended_edge_bps - reference.recommended_edge_bps, 3),
        degraded_market_ids=degraded_market_ids,
        reasons=tuple(reasons),
        reference_stress_leg_market_ids=reference.stress_leg_market_ids,
        reference_stress_driver_reasons=reference.stress_driver_reasons,
    )



def assess_structural_pair(
    *,
    pair_id: str,
    trade_template: str,
    displayed_edge_bps: float,
    leg_plan: tuple[dict[str, str], ...],
    features_by_market: Mapping[str, MarketFeature],
) -> StructuralArbAssessment:
    normalized_pair_id = str(pair_id).strip()
    if not normalized_pair_id or not trade_template or not leg_plan:
        return StructuralArbAssessment(pair_id=normalized_pair_id)

    simulation = simulate_structural_pair_fill(
        pair_id=normalized_pair_id,
        trade_template=trade_template,
        leg_plan=leg_plan,
        features_by_market=features_by_market,
    )
    if not simulation.leg_fills:
        return StructuralArbAssessment(pair_id=normalized_pair_id)

    fee_floor_bps = round(simulation.fee_burden_bps, 3)
    executable_edge_bps = _execution_edge_bps(
        displayed_edge_bps=displayed_edge_bps,
        effective_spread_bps=simulation.effective_spread_bps,
        slippage_reserve_bps=simulation.slippage_reserve_bps,
        fee_floor_bps=fee_floor_bps,
    )
    recommended_simulation = simulation
    if simulation.recommended_notional > 0.0 and abs(simulation.recommended_notional - simulation.target_notional) > 0.01:
        resized = simulate_structural_pair_fill(
            pair_id=normalized_pair_id,
            trade_template=trade_template,
            leg_plan=leg_plan,
            features_by_market=features_by_market,
            target_notional=simulation.recommended_notional,
        )
        if resized.leg_fills:
            recommended_simulation = resized
    recommended_edge_bps = _execution_edge_bps(
        displayed_edge_bps=displayed_edge_bps,
        effective_spread_bps=recommended_simulation.effective_spread_bps,
        slippage_reserve_bps=recommended_simulation.slippage_reserve_bps,
        fee_floor_bps=fee_floor_bps,
    )

    min_liquidity = min(
        _safe_float(features_by_market[leg.market_id].liquidity_score, 0.0)
        for leg in simulation.leg_fills
        if leg.market_id in features_by_market
    )
    min_volume = min(
        _safe_float(features_by_market[leg.market_id].volume, 0.0)
        for leg in simulation.leg_fills
        if leg.market_id in features_by_market
    )
    is_bundle = trade_template == "sell_complementary_bundle" or len(simulation.leg_fills) > 2

    reasons: list[str] = []
    if executable_edge_bps <= 0.0:
        reasons.append("executable_edge_non_positive")
    if simulation.fill_confidence < 0.45:
        reasons.append("fill_confidence_too_low")
    elif simulation.fill_confidence < 0.7:
        reasons.append("fill_confidence_thin")
    if simulation.partial_fill_status == "blocked":
        reasons.append("pair_partial_fill_blocked")
        reasons.append("depth_capacity_insufficient")
    elif simulation.partial_fill_status == "clipped":
        reasons.append("pair_partial_fill_clipped")
        reasons.append("depth_capacity_thin")
    elif simulation.depth_utilization > 1.0:
        reasons.append("depth_utilization_too_high")
        reasons.append("depth_capacity_insufficient")
    elif simulation.depth_utilization > 0.45:
        reasons.append("depth_utilization_thin")
        reasons.append("depth_capacity_thin")
    if min_liquidity < 0.4:
        reasons.append("liquidity_score_too_low")
    elif min_liquidity < 0.55:
        reasons.append("liquidity_score_thin")
    if min_volume < 3000.0:
        reasons.append("volume_too_low")
    elif min_volume < 6000.0:
        reasons.append("volume_thin")
    if is_bundle and simulation.depth_asymmetry_ratio >= 2.0:
        reasons.append("bundle_depth_asymmetry_thin")
    if simulation.resize_driver == "asymmetric_bundle_buffer":
        reasons.append("pair_resized_for_asymmetry")

    blocked_reasons = {
        "executable_edge_non_positive",
        "fill_confidence_too_low",
        "pair_partial_fill_blocked",
        "depth_utilization_too_high",
        "liquidity_score_too_low",
        "volume_too_low",
    }
    if any(reason in blocked_reasons for reason in reasons):
        viability_status = "blocked"
        notional_hint = 0.0
    elif reasons:
        viability_status = "thin"
        notional_hint = 1.0
    else:
        viability_status = "viable"
        notional_hint = 2.0

    return StructuralArbAssessment(
        pair_id=normalized_pair_id,
        target_notional=simulation.target_notional,
        executable_notional=simulation.executable_notional,
        unfilled_notional=simulation.unfilled_notional,
        fill_ratio=simulation.fill_ratio,
        partial_fill_status=simulation.partial_fill_status,
        recommended_notional=simulation.recommended_notional,
        depth_asymmetry_ratio=simulation.depth_asymmetry_ratio,
        resize_driver=simulation.resize_driver,
        resize_driver_market_ids=simulation.resize_driver_market_ids,
        stress_leg_market_ids=simulation.stress_leg_market_ids,
        stress_driver_reasons=simulation.stress_driver_reasons,
        capacity_bottleneck_market_ids=simulation.capacity_bottleneck_market_ids,
        depth_capacity_notional=simulation.depth_capacity_notional,
        depth_utilization=simulation.depth_utilization,
        displayed_edge_bps=round(_safe_float(displayed_edge_bps, 0.0), 3),
        effective_spread_bps=simulation.effective_spread_bps,
        slippage_reserve_bps=simulation.slippage_reserve_bps,
        fee_floor_bps=fee_floor_bps,
        executable_edge_bps=executable_edge_bps,
        recommended_edge_bps=recommended_edge_bps,
        simulated_edge_bps=simulation.simulated_edge_bps,
        fill_confidence=simulation.fill_confidence,
        notional_hint=notional_hint,
        viability_status=viability_status,
        viability_reasons=tuple(reasons),
        leg_fill_assumptions=tuple(_serialize_leg_fill(leg) for leg in simulation.leg_fills),
    )
