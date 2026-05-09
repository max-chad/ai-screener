import pytest

from src.signals.features import MarketFeature
from src.strategies.structural_monitor import (
    annotate_structural_relations,
    generate_structural_monitor_rows,
)



def test_generate_structural_monitor_rows_emits_monitor_only_rows_for_claim_graph_relations() -> None:
    rows = generate_structural_monitor_rows(
        [
            MarketFeature(
                market_id="m-a",
                token_id="tok-a",
                claim_cluster_id="semantic:claim-cpi-apr-2026",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-b",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.51,
                spread_bps=18.0,
                volume=5000.0,
                liquidity_score=0.71,
            ),
            MarketFeature(
                market_id="m-b",
                token_id="tok-b",
                claim_cluster_id="semantic:claim-cpi-apr-2026",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-a",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.49,
                spread_bps=16.0,
                volume=4700.0,
                liquidity_score=0.69,
            ),
            MarketFeature(
                market_id="m-c",
                token_id="tok-c",
                claim_cluster_id="semantic-subject:claim-cpi-apr-2026",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-d",),
                claim_graph_relation_types=("near_equivalent",),
                reference_price=0.52,
                spread_bps=20.0,
                volume=5200.0,
                liquidity_score=0.66,
            ),
            MarketFeature(
                market_id="m-d",
                token_id="tok-d",
                claim_cluster_id="semantic-subject:claim-cpi-apr-2026",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-c",),
                claim_graph_relation_types=("near_equivalent",),
                reference_price=0.48,
                spread_bps=21.0,
                volume=4800.0,
                liquidity_score=0.64,
            ),
        ]
    )

    by_id = {row["id"]: row for row in rows}

    exact_row = by_id["structural_exact_equivalent_monitor:m-a"]
    near_row = by_id["structural_near_equivalent_monitor:m-c"]

    assert exact_row["monitor_only"] is True
    assert exact_row["trade_side"] == ""
    assert exact_row["claim_relation_type"] == "exact_equivalent"
    assert exact_row["claim_relation_peer_count"] == 1
    assert exact_row["claim_relation_peer_market_ids"] == ["m-b"]
    assert 0.0 < exact_row["signal_strength"] < 1.0

    assert near_row["monitor_only"] is True
    assert near_row["claim_relation_type"] == "near_equivalent"
    assert near_row["claim_relation_peer_market_ids"] == ["m-d"]


def test_generate_structural_monitor_rows_scopes_token_outcome_ids() -> None:
    rows = generate_structural_monitor_rows(
        [
            MarketFeature(
                market_id="m-outcome-struct",
                token_id="tok-yes",
                outcome="Yes",
                outcome_index=0,
                outcome_side="yes",
                claim_graph_peer_market_ids=("m-peer",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.58,
            ),
            MarketFeature(
                market_id="m-outcome-struct",
                token_id="tok-no",
                outcome="No",
                outcome_index=1,
                outcome_side="no",
                claim_graph_peer_market_ids=("m-peer",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.42,
            ),
        ]
    )

    exact_rows = [row for row in rows if row["family"] == "structural_exact_equivalent_monitor"]
    assert {row["id"] for row in exact_rows} == {
        "structural_exact_equivalent_monitor:m-outcome-struct:tok-yes",
        "structural_exact_equivalent_monitor:m-outcome-struct:tok-no",
    }
    assert {row["outcome_side"] for row in exact_rows} == {"yes", "no"}



def test_annotate_structural_relations_detects_complementary_actions_within_same_cluster() -> None:
    annotated = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-cut",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates in June 2026?",
            ),
            MarketFeature(
                market_id="m-hold",
                claim_cluster_id="event:e-fed",
                question="Will the Fed hold rates in June 2026?",
            ),
            MarketFeature(
                market_id="m-solo",
                claim_cluster_id="event:e-other",
                question="Will inflation fall in June 2026?",
            ),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}

    assert by_market["m-cut"].claim_relation_count == 1
    assert by_market["m-cut"].claim_relation_peer_market_ids == ("m-hold",)
    assert by_market["m-cut"].claim_relation_types == ("complementary_action",)
    assert by_market["m-hold"].claim_relation_types == ("complementary_action",)
    assert "subset" not in by_market["m-cut"].claim_relation_types
    assert "superset" not in by_market["m-cut"].claim_relation_types
    assert by_market["m-solo"].claim_relation_count == 0
    assert by_market["m-solo"].claim_relation_types == ()



def test_annotate_structural_relations_detects_timeframe_ladders() -> None:
    annotated = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-june",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by June 2026?",
            ),
            MarketFeature(
                market_id="m-july",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by July 2026?",
            ),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}

    assert by_market["m-june"].claim_relation_types == ("subset", "timeframe_ladder")
    assert by_market["m-july"].claim_relation_types == ("superset", "timeframe_ladder")



def test_annotate_structural_relations_avoids_subset_tags_for_incomparable_temporal_families() -> None:
    annotated = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-by-june-50",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by at least 50 bps by June 2026?",
            ),
            MarketFeature(
                market_id="m-after-june-25",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by at least 25 bps after June 2026?",
            ),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}

    assert by_market["m-by-june-50"].claim_relation_types == ()
    assert by_market["m-after-june-25"].claim_relation_types == ()



def test_annotate_structural_relations_detects_threshold_and_comparator_splits() -> None:
    annotated = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-25",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by at least 25 bps in June 2026?",
            ),
            MarketFeature(
                market_id="m-50",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by at least 50 bps in June 2026?",
            ),
            MarketFeature(
                market_id="m-over-25",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by above 25 bps in June 2026?",
            ),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}

    assert "threshold_ladder" in by_market["m-25"].claim_relation_types
    assert "threshold_ladder" in by_market["m-50"].claim_relation_types
    assert "comparator_split" in by_market["m-25"].claim_relation_types
    assert "comparator_split" in by_market["m-over-25"].claim_relation_types
    assert "superset" in by_market["m-25"].claim_relation_types
    assert "subset" in by_market["m-50"].claim_relation_types
    assert "subset" in by_market["m-over-25"].claim_relation_types



def test_annotate_structural_relations_treats_equivalent_deadlines_as_same_scope() -> None:
    annotated = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-by-july",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by July 2026?",
            ),
            MarketFeature(
                market_id="m-before-august",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates before August 1, 2026?",
            ),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}

    assert by_market["m-by-july"].claim_relation_count == 0
    assert by_market["m-by-july"].claim_relation_types == ()
    assert by_market["m-before-august"].claim_relation_count == 0
    assert by_market["m-before-august"].claim_relation_types == ()



def test_generate_structural_monitor_rows_emits_monitor_only_rows_for_relation_types() -> None:
    features = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-cut",
                token_id="tok-cut",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by at least 25 bps in June 2026?",
                reference_price=0.41,
                spread_bps=37.0,
                volume=12000,
                liquidity_score=0.62,
            ),
            MarketFeature(
                market_id="m-hold",
                token_id="tok-hold",
                claim_cluster_id="event:e-fed",
                question="Will the Fed hold rates by at least 25 bps in June 2026?",
                reference_price=0.39,
                spread_bps=29.0,
                volume=11000,
                liquidity_score=0.58,
            ),
            MarketFeature(
                market_id="m-over",
                token_id="tok-over",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by above 25 bps in June 2026?",
                reference_price=0.24,
                volume=9000,
                liquidity_score=0.45,
            ),
        ]
    )

    rows = generate_structural_monitor_rows(features)
    by_id = {row["id"]: row for row in rows}

    assert "structural_complementary_action_monitor:m-cut" in by_id
    assert "structural_comparator_split_monitor:m-cut" in by_id
    complement_row = by_id["structural_complementary_action_monitor:m-cut"]
    comparator_row = by_id["structural_comparator_split_monitor:m-cut"]
    assert complement_row["monitor_only"] is True
    assert complement_row["trade_side"] == ""
    assert complement_row["market_id"] == "m-cut"
    assert complement_row["token_id"] == "tok-cut"
    assert complement_row["claim_relation_type"] == "complementary_action"
    assert complement_row["claim_relation_peer_market_ids"] == ["m-hold"]
    assert comparator_row["claim_relation_peer_market_ids"] == ["m-over"]
    assert complement_row["spread_bps"] == 37.0
    assert 0.0 < complement_row["signal_strength"] < 1.0



def test_generate_structural_monitor_rows_adds_pair_trade_templates_for_equivalent_and_strict_subset_edges() -> None:
    equivalent_rows = generate_structural_monitor_rows(
        [
            MarketFeature(
                market_id="m-rich",
                token_id="tok-rich",
                claim_cluster_id="semantic:claim-cpi-apr-2026",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-cheap",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.63,
                spread_bps=12.0,
                volume=7000.0,
                liquidity_score=0.71,
            ),
            MarketFeature(
                market_id="m-cheap",
                token_id="tok-cheap",
                claim_cluster_id="semantic:claim-cpi-apr-2026",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-rich",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.54,
                spread_bps=9.0,
                volume=7200.0,
                liquidity_score=0.69,
            ),
        ]
    )
    by_id = {row["id"]: row for row in equivalent_rows}

    rich_row = by_id["structural_exact_equivalent_monitor:m-rich"]
    cheap_row = by_id["structural_exact_equivalent_monitor:m-cheap"]

    assert rich_row["structural_dislocation_case"] == "equivalent_price_gap"
    assert rich_row["structural_trade_template"] == "sell_rich_buy_cheap"
    assert rich_row["structural_anchor_market_ids"] == ["m-rich", "m-cheap"]
    assert rich_row["structural_net_edge_bps"] > 0.0
    assert rich_row["structural_opportunity_rank"] == 1
    assert rich_row["structural_pair_id"] == "structural_pair:sell_rich_buy_cheap:m-cheap:m-rich"
    assert rich_row["structural_leg_plan"] == [
        {"market_id": "m-rich", "action": "sell", "role": "primary"},
        {"market_id": "m-cheap", "action": "buy", "role": "hedge"},
    ]
    assert rich_row["structural_pair_notional_hint"] == 2.0
    assert rich_row["structural_pair_cost_floor_bps"] == pytest.approx(30.3, abs=0.001)
    assert rich_row["structural_pair_displayed_edge_bps"] == pytest.approx(900.0, abs=0.001)
    assert rich_row["structural_pair_effective_spread_bps"] == pytest.approx(10.5, abs=0.001)
    assert rich_row["structural_pair_slippage_reserve_bps"] > 0.0
    assert rich_row["structural_pair_fee_floor_bps"] == pytest.approx(12.0, abs=0.001)
    assert rich_row["structural_pair_target_notional"] > 0.0
    assert rich_row["structural_pair_depth_capacity_notional"] > 0.0
    assert rich_row["structural_pair_depth_utilization"] > 0.0
    assert rich_row["structural_pair_executable_edge_bps"] > 0.0
    assert rich_row["structural_pair_viability_status"] == "viable"
    assert rich_row["structural_pair_viability_reasons"] == []
    assert rich_row["structural_pair_simulated_edge_bps"] > 0.0
    assert rich_row["structural_pair_fill_confidence"] > 0.0
    assert len(rich_row["structural_leg_fill_assumptions"]) == 2
    assert rich_row["structural_leg_fill_assumptions"][0]["market_id"] == "m-rich"
    assert rich_row["structural_leg_fill_assumptions"][0]["action"] == "sell"
    assert rich_row["structural_leg_fill_assumptions"][0]["effective_spread_bps"] == pytest.approx(6.0, abs=0.001)
    assert rich_row["structural_leg_fill_assumptions"][0]["target_notional"] == pytest.approx(
        rich_row["structural_pair_target_notional"], abs=0.001
    )
    assert rich_row["structural_leg_fill_assumptions"][0]["available_depth_notional"] > 0.0
    assert rich_row["structural_leg_fill_assumptions"][0]["depth_utilization"] > 0.0
    assert rich_row["structural_leg_fill_assumptions"][0]["depth_penalty_bps"] >= 0.0
    assert rich_row["structural_leg_fill_assumptions"][0]["fee_bps"] == pytest.approx(6.0, abs=0.001)
    assert rich_row["structural_leg_fill_assumptions"][0]["fee_source"] == "missing_fallback"
    assert "delay_penalty_bps" in rich_row["structural_leg_fill_assumptions"][0]
    assert "unwind_penalty_bps" in rich_row["structural_leg_fill_assumptions"][0]
    assert rich_row["structural_leg_fill_assumptions"][1]["market_id"] == "m-cheap"
    assert rich_row["structural_leg_fill_assumptions"][1]["action"] == "buy"
    assert rich_row["structural_leg_fill_assumptions"][1]["effective_spread_bps"] == pytest.approx(4.5, abs=0.001)
    assert rich_row["structural_leg_fill_assumptions"][1]["target_notional"] == pytest.approx(
        rich_row["structural_pair_target_notional"], abs=0.001
    )
    assert rich_row["structural_leg_fill_assumptions"][1]["available_depth_notional"] > 0.0
    assert rich_row["structural_leg_fill_assumptions"][1]["depth_utilization"] > 0.0
    assert rich_row["structural_leg_fill_assumptions"][1]["depth_penalty_bps"] >= 0.0
    assert cheap_row["structural_trade_template"] == ""
    assert cheap_row["structural_net_edge_bps"] == 0.0
    assert cheap_row["structural_pair_id"] == ""
    assert cheap_row["structural_leg_plan"] == []
    assert cheap_row["structural_pair_notional_hint"] == 0.0
    assert cheap_row["structural_pair_cost_floor_bps"] == 0.0

    subset_features = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-25",
                token_id="tok-25",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by at least 25 bps in June 2026?",
                reference_price=0.45,
                spread_bps=14.0,
                volume=12000.0,
                liquidity_score=0.63,
            ),
            MarketFeature(
                market_id="m-50",
                token_id="tok-50",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by at least 50 bps in June 2026?",
                reference_price=0.61,
                spread_bps=13.0,
                volume=11500.0,
                liquidity_score=0.61,
            ),
        ]
    )
    subset_rows = generate_structural_monitor_rows(subset_features)
    subset_by_id = {row["id"]: row for row in subset_rows}

    strict_row = subset_by_id["structural_threshold_ladder_monitor:m-50"]
    loose_row = subset_by_id["structural_threshold_ladder_monitor:m-25"]
    subset_row = subset_by_id["structural_subset_monitor:m-50"]
    superset_row = subset_by_id["structural_superset_monitor:m-25"]

    assert strict_row["structural_dislocation_case"] == "strict_threshold_overpriced"
    assert strict_row["structural_trade_template"] == "sell_strict_buy_loose"
    assert strict_row["structural_anchor_market_ids"] == ["m-50", "m-25"]
    assert strict_row["structural_net_edge_bps"] > 0.0
    assert strict_row["structural_pair_id"] == "structural_pair:sell_strict_buy_loose:m-25:m-50"
    assert strict_row["structural_leg_plan"] == [
        {"market_id": "m-50", "action": "sell", "role": "primary"},
        {"market_id": "m-25", "action": "buy", "role": "hedge"},
    ]
    assert strict_row["structural_pair_notional_hint"] == 2.0
    assert strict_row["structural_pair_cost_floor_bps"] == pytest.approx(30.7, abs=0.001)
    assert strict_row["structural_pair_displayed_edge_bps"] == pytest.approx(1600.0, abs=0.001)
    assert strict_row["structural_pair_effective_spread_bps"] == pytest.approx(13.5, abs=0.001)
    assert strict_row["structural_pair_slippage_reserve_bps"] > 0.0
    assert strict_row["structural_pair_fee_floor_bps"] == pytest.approx(12.0, abs=0.001)
    assert strict_row["structural_pair_target_notional"] > 0.0
    assert strict_row["structural_pair_depth_capacity_notional"] > 0.0
    assert strict_row["structural_pair_depth_utilization"] > 0.0
    assert strict_row["structural_pair_executable_edge_bps"] > 0.0
    assert strict_row["structural_pair_viability_status"] == "viable"
    assert strict_row["structural_pair_viability_reasons"] == []
    assert loose_row["structural_trade_template"] == ""
    assert loose_row["structural_net_edge_bps"] == 0.0
    assert subset_row["claim_relation_type"] == "subset"
    assert subset_row["claim_relation_peer_market_ids"] == ["m-25"]
    assert subset_row["structural_trade_template"] == "sell_strict_buy_loose"
    assert subset_row["structural_pair_id"] == strict_row["structural_pair_id"]
    assert superset_row["claim_relation_type"] == "superset"
    assert superset_row["claim_relation_peer_market_ids"] == ["m-50"]
    assert superset_row["structural_trade_template"] == ""
    assert superset_row["structural_net_edge_bps"] == 0.0



def test_generate_structural_monitor_rows_adds_sell_bundle_template_for_complementary_overround() -> None:
    features = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-cut",
                token_id="tok-cut",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates in June 2026?",
                reference_price=0.62,
                spread_bps=11.0,
                volume=9000.0,
                liquidity_score=0.59,
            ),
            MarketFeature(
                market_id="m-hold",
                token_id="tok-hold",
                claim_cluster_id="event:e-fed",
                question="Will the Fed hold rates in June 2026?",
                reference_price=0.46,
                spread_bps=10.0,
                volume=9100.0,
                liquidity_score=0.58,
            ),
        ]
    )

    rows = generate_structural_monitor_rows(features)
    by_id = {row["id"]: row for row in rows}
    cut_row = by_id["structural_complementary_action_monitor:m-cut"]
    hold_row = by_id["structural_complementary_action_monitor:m-hold"]

    assert cut_row["structural_dislocation_case"] == "complement_overround"
    assert cut_row["structural_trade_template"] == "sell_complementary_bundle"
    assert cut_row["structural_anchor_market_ids"] == ["m-cut", "m-hold"]
    assert cut_row["structural_net_edge_bps"] > 0.0
    assert cut_row["structural_pair_id"] == "structural_pair:sell_complementary_bundle:m-cut:m-hold"
    assert cut_row["structural_leg_plan"] == [
        {"market_id": "m-cut", "action": "sell", "role": "bundle_leg"},
        {"market_id": "m-hold", "action": "sell", "role": "bundle_leg"},
    ]
    assert cut_row["structural_pair_notional_hint"] == 2.0
    assert cut_row["structural_pair_cost_floor_bps"] == pytest.approx(31.0, abs=0.001)
    assert cut_row["structural_pair_composition_mode"] == "pair"
    assert cut_row["structural_pair_composition_leg_count"] == 2
    assert cut_row["structural_pair_composition_market_ids"] == ["m-cut", "m-hold"]
    assert cut_row["structural_pair_displayed_edge_bps"] == pytest.approx(800.0, abs=0.001)
    assert cut_row["structural_pair_effective_spread_bps"] == pytest.approx(10.5, abs=0.001)
    assert cut_row["structural_pair_slippage_reserve_bps"] > 0.0
    assert cut_row["structural_pair_fee_floor_bps"] == pytest.approx(12.0, abs=0.001)
    assert cut_row["structural_pair_target_notional"] > 0.0
    assert cut_row["structural_pair_depth_capacity_notional"] > 0.0
    assert cut_row["structural_pair_depth_utilization"] > 0.0
    assert cut_row["structural_pair_executable_edge_bps"] > 0.0
    assert cut_row["structural_pair_viability_status"] == "viable"
    assert cut_row["structural_pair_viability_reasons"] == []
    assert cut_row["structural_pair_simulated_edge_bps"] > 0.0
    assert cut_row["structural_pair_fill_confidence"] > 0.0
    assert len(cut_row["structural_leg_fill_assumptions"]) == 2
    assert hold_row["structural_trade_template"] == "sell_complementary_bundle"
    assert hold_row["structural_net_edge_bps"] > 0.0
    assert hold_row["structural_pair_id"] == cut_row["structural_pair_id"]
    assert hold_row["structural_leg_plan"] == cut_row["structural_leg_plan"]


def test_generate_structural_monitor_rows_promotes_generalized_complementary_bundle() -> None:
    features = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-cut",
                token_id="tok-cut",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates in June 2026?",
                reference_price=0.62,
                spread_bps=8.0,
                volume=8000.0,
                liquidity_score=0.9,
                bid_depth_notional=22.0,
            ),
            MarketFeature(
                market_id="m-hold",
                token_id="tok-hold",
                claim_cluster_id="event:e-fed",
                question="Will the Fed hold rates in June 2026?",
                reference_price=0.27,
                spread_bps=8.0,
                volume=8000.0,
                liquidity_score=0.9,
                bid_depth_notional=80.0,
            ),
            MarketFeature(
                market_id="m-hike",
                token_id="tok-hike",
                claim_cluster_id="event:e-fed",
                question="Will the Fed hike rates in June 2026?",
                reference_price=0.21,
                spread_bps=8.0,
                volume=8000.0,
                liquidity_score=0.9,
                bid_depth_notional=90.0,
            ),
        ]
    )

    rows = generate_structural_monitor_rows(features)
    by_id = {row["id"]: row for row in rows}
    cut_row = by_id["structural_complementary_action_monitor:m-cut"]
    hold_row = by_id["structural_complementary_action_monitor:m-hold"]

    assert cut_row["structural_trade_template"] == "sell_complementary_bundle"
    assert cut_row["structural_anchor_market_ids"] == ["m-cut", "m-hike", "m-hold"]
    assert cut_row["structural_pair_id"] == "structural_pair:sell_complementary_bundle:m-cut:m-hike:m-hold"
    assert cut_row["structural_pair_composition_mode"] == "generalized_bundle"
    assert cut_row["structural_pair_composition_leg_count"] == 3
    assert cut_row["structural_pair_composition_market_ids"] == ["m-cut", "m-hike", "m-hold"]
    assert cut_row["structural_pair_search_leg_count"] == 3
    assert cut_row["structural_pair_search_market_ids"] == ["m-cut", "m-hike", "m-hold"]
    assert cut_row["structural_pair_excluded_market_ids"] == []
    assert cut_row["structural_pair_selection_reason"] == "full_bundle"
    assert cut_row["structural_pair_admissible_combination_count"] == 3
    assert cut_row["structural_pair_displayed_edge_bps"] == pytest.approx(1000.0, abs=0.001)
    assert cut_row["structural_pair_recommended_notional"] > 0.0
    assert len(cut_row["structural_leg_plan"]) == 3
    assert hold_row["structural_pair_id"] == cut_row["structural_pair_id"]



def test_generate_structural_monitor_rows_selects_admissible_sub_basket_from_cross_leg_cluster() -> None:
    features = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-leave",
                token_id="tok-leave",
                claim_cluster_id="event:e-election",
                question="Will Alice leave office in 2026?",
                reference_price=0.67,
                spread_bps=7.0,
                volume=9000.0,
                liquidity_score=0.84,
                bid_depth_notional=75.0,
            ),
            MarketFeature(
                market_id="m-win",
                token_id="tok-win",
                claim_cluster_id="event:e-election",
                question="Will Alice win in 2026?",
                reference_price=0.39,
                spread_bps=8.0,
                volume=8700.0,
                liquidity_score=0.82,
                bid_depth_notional=72.0,
            ),
            MarketFeature(
                market_id="m-nominate",
                token_id="tok-nominate",
                claim_cluster_id="event:e-election",
                question="Will Alice be nominated in 2026?",
                reference_price=0.18,
                spread_bps=6.0,
                volume=8600.0,
                liquidity_score=0.81,
                bid_depth_notional=70.0,
            ),
            MarketFeature(
                market_id="m-approve",
                token_id="tok-approve",
                claim_cluster_id="event:e-election",
                question="Will Alice approve the bill in 2026?",
                reference_price=0.14,
                spread_bps=6.0,
                volume=8400.0,
                liquidity_score=0.79,
                bid_depth_notional=68.0,
            ),
        ]
    )

    rows = generate_structural_monitor_rows(features)
    by_id = {row["id"]: row for row in rows}
    leave_row = by_id["structural_complementary_action_monitor:m-leave"]

    assert leave_row["structural_trade_template"] == "sell_complementary_bundle"
    assert leave_row["structural_anchor_market_ids"] == ["m-leave", "m-win"]
    assert leave_row["structural_pair_id"] == "structural_pair:sell_complementary_bundle:m-leave:m-win"
    assert leave_row["structural_pair_composition_mode"] == "pair"
    assert leave_row["structural_pair_composition_leg_count"] == 2
    assert leave_row["structural_pair_composition_market_ids"] == ["m-leave", "m-win"]
    assert leave_row["structural_pair_search_leg_count"] == 4
    assert leave_row["structural_pair_search_market_ids"] == ["m-approve", "m-leave", "m-nominate", "m-win"]
    assert leave_row["structural_pair_excluded_market_ids"] == ["m-approve", "m-nominate"]
    assert leave_row["structural_pair_selection_reason"] == "admissible_sub_basket"
    assert leave_row["structural_pair_admissible_combination_count"] == 3
    assert leave_row["structural_pair_displayed_edge_bps"] == pytest.approx(600.0, abs=0.001)
    assert leave_row["structural_pair_recommended_notional"] > 0.0
    assert len(leave_row["structural_leg_plan"]) == 2



def test_generate_structural_monitor_rows_compares_selected_subset_against_full_bundle_under_mixed_depth() -> None:
    features = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-cut",
                token_id="tok-cut",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates in June 2026?",
                reference_price=0.67,
                spread_bps=8.0,
                volume=8000.0,
                liquidity_score=0.9,
                bid_depth_notional=80.0,
            ),
            MarketFeature(
                market_id="m-hold",
                token_id="tok-hold",
                claim_cluster_id="event:e-fed",
                question="Will the Fed hold rates in June 2026?",
                reference_price=0.39,
                spread_bps=8.0,
                volume=8000.0,
                liquidity_score=0.9,
                bid_depth_notional=75.0,
            ),
            MarketFeature(
                market_id="m-hike",
                token_id="tok-hike",
                claim_cluster_id="event:e-fed",
                question="Will the Fed hike rates in June 2026?",
                reference_price=0.08,
                spread_bps=8.0,
                volume=8000.0,
                liquidity_score=0.9,
                bid_depth_notional=4.0,
            ),
        ]
    )

    rows = generate_structural_monitor_rows(features)
    by_id = {row["id"]: row for row in rows}
    cut_row = by_id["structural_complementary_action_monitor:m-cut"]

    assert cut_row["structural_anchor_market_ids"] == ["m-cut", "m-hold"]
    assert cut_row["structural_pair_selection_reason"] == "admissible_sub_basket"
    assert cut_row["structural_pair_excluded_market_ids"] == ["m-hike"]
    assert cut_row["structural_pair_comparison_mode"] == "selected_subset_vs_full_bundle"
    assert cut_row["structural_pair_comparison_reference_market_ids"] == ["m-cut", "m-hike", "m-hold"]
    assert cut_row["structural_pair_comparison_reference_leg_count"] == 3
    assert cut_row["structural_pair_comparison_reference_partial_fill_status"] == "clipped"
    assert cut_row["structural_pair_comparison_reference_viability_status"] == "thin"
    assert cut_row["structural_pair_comparison_reference_score"] == pytest.approx(0.267, abs=0.001)
    assert cut_row["structural_pair_comparison_reference_recommended_notional"] == pytest.approx(4.0, abs=0.001)
    assert cut_row["structural_pair_comparison_reference_recommended_edge_bps"] == pytest.approx(1334.0, abs=0.001)
    assert cut_row["structural_pair_comparison_score_delta"] == pytest.approx(0.308, abs=0.001)
    assert cut_row["structural_pair_comparison_recommended_notional_delta"] == pytest.approx(16.0, abs=0.001)
    assert cut_row["structural_pair_comparison_recommended_edge_bps_delta"] == pytest.approx(-758.667, abs=0.01)
    assert cut_row["structural_pair_comparison_degraded_market_ids"] == ["m-hike"]
    assert cut_row["structural_pair_stress_leg_market_ids"] == []
    assert cut_row["structural_pair_stress_driver_reasons"] == [
        "missing_fee_source",
        "missing_adverse_selection_delay_source",
    ]
    assert cut_row["structural_pair_comparison_reference_stress_leg_market_ids"] == ["m-hike"]
    assert "capacity_clipped" in cut_row["structural_pair_comparison_reference_stress_driver_reasons"]
    assert "selected_subset_preserves_notional" in cut_row["structural_pair_comparison_reasons"]
    assert "selected_subset_improves_viability" in cut_row["structural_pair_comparison_reasons"]
    assert "full_bundle_partial_fill_worse" in cut_row["structural_pair_comparison_reasons"]



def test_generate_structural_monitor_rows_marks_thin_and_blocked_pair_viability() -> None:
    rows = generate_structural_monitor_rows(
        [
            MarketFeature(
                market_id="m-thin-rich",
                token_id="tok-thin-rich",
                claim_cluster_id="semantic:thin",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-thin-cheap",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.61,
                spread_bps=18.0,
                volume=4800.0,
                liquidity_score=0.52,
            ),
            MarketFeature(
                market_id="m-thin-cheap",
                token_id="tok-thin-cheap",
                claim_cluster_id="semantic:thin",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-thin-rich",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.52,
                spread_bps=16.0,
                volume=5000.0,
                liquidity_score=0.57,
            ),
            MarketFeature(
                market_id="m-block-rich",
                token_id="tok-block-rich",
                claim_cluster_id="semantic:block",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-block-cheap",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.64,
                spread_bps=24.0,
                volume=2200.0,
                liquidity_score=0.36,
            ),
            MarketFeature(
                market_id="m-block-cheap",
                token_id="tok-block-cheap",
                claim_cluster_id="semantic:block",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-block-rich",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.53,
                spread_bps=18.0,
                volume=2600.0,
                liquidity_score=0.44,
            ),
        ]
    )
    by_id = {row["id"]: row for row in rows}

    thin_row = by_id["structural_exact_equivalent_monitor:m-thin-rich"]
    blocked_row = by_id["structural_exact_equivalent_monitor:m-block-rich"]

    assert thin_row["structural_pair_viability_status"] == "thin"
    assert thin_row["structural_pair_notional_hint"] == 1.0
    assert thin_row["structural_pair_executable_edge_bps"] > 0.0
    assert "liquidity_score_thin" in thin_row["structural_pair_viability_reasons"]
    assert "volume_thin" in thin_row["structural_pair_viability_reasons"]

    assert blocked_row["structural_pair_viability_status"] == "blocked"
    assert blocked_row["structural_pair_notional_hint"] == 0.0
    assert blocked_row["structural_pair_executable_edge_bps"] >= 0.0
    assert "liquidity_score_too_low" in blocked_row["structural_pair_viability_reasons"]
    assert "volume_too_low" in blocked_row["structural_pair_viability_reasons"]
