from src.signals.features import MarketFeature
from src.strategies.structural_monitor import (
    annotate_structural_relations,
    generate_structural_monitor_rows,
)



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

    assert by_market["m-june"].claim_relation_types == ("timeframe_ladder",)
    assert by_market["m-july"].claim_relation_types == ("timeframe_ladder",)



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



def test_annotate_structural_relations_ignores_intra_market_title_rules_mismatch() -> None:
    annotated = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-title-a",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates in June 2026?",
                rules_text="This market resolves YES if the Fed cuts rates in June 2026.",
            ),
            MarketFeature(
                market_id="m-title-b",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates in June 2026?",
                rules_text="This market resolves YES if the Fed holds rates unchanged in June 2026.",
            ),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}

    assert by_market["m-title-a"].claim_relation_count == 0
    assert by_market["m-title-a"].claim_relation_types == ()
    assert by_market["m-title-b"].claim_relation_count == 0
    assert by_market["m-title-b"].claim_relation_types == ()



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



def test_annotate_structural_relations_ignores_opposite_temporal_operators() -> None:
    annotated = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-after-june",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates after June 2026?",
            ),
            MarketFeature(
                market_id="m-by-june",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by June 2026?",
            ),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}

    assert by_market["m-after-june"].claim_relation_count == 0
    assert by_market["m-after-june"].claim_relation_types == ()
    assert by_market["m-by-june"].claim_relation_count == 0
    assert by_market["m-by-june"].claim_relation_types == ()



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
    assert complement_row["claim_relation_types"] == ["complementary_action"]
    assert complement_row["claim_relation_peer_market_ids"] == ["m-hold"]
    assert comparator_row["claim_relation_peer_market_ids"] == ["m-over"]
    assert complement_row["spread_bps"] == 37.0
    assert 0.0 < complement_row["signal_strength"] < 1.0



def test_generate_structural_monitor_rows_computes_pair_level_gap_bps() -> None:
    features = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-cut-overlap",
                token_id="tok-cut-overlap",
                claim_cluster_id="event:e-overlap",
                question="Will the Fed cut rates in June 2026?",
                reference_price=0.62,
            ),
            MarketFeature(
                market_id="m-hold-overlap",
                token_id="tok-hold-overlap",
                claim_cluster_id="event:e-overlap",
                question="Will the Fed hold rates in June 2026?",
                reference_price=0.55,
            ),
            MarketFeature(
                market_id="m-threshold-loose",
                token_id="tok-threshold-loose",
                claim_cluster_id="event:e-threshold",
                question="Will the Fed cut rates by at least 25 bps in June 2026?",
                reference_price=0.30,
            ),
            MarketFeature(
                market_id="m-threshold-strict",
                token_id="tok-threshold-strict",
                claim_cluster_id="event:e-threshold",
                question="Will the Fed cut rates by at least 50 bps in June 2026?",
                reference_price=0.41,
            ),
            MarketFeature(
                market_id="m-time-early",
                token_id="tok-time-early",
                claim_cluster_id="event:e-time",
                question="Will the Fed cut rates by June 2026?",
                reference_price=0.44,
            ),
            MarketFeature(
                market_id="m-time-late",
                token_id="tok-time-late",
                claim_cluster_id="event:e-time",
                question="Will the Fed cut rates by July 2026?",
                reference_price=0.35,
            ),
            MarketFeature(
                market_id="m-comparator-loose",
                token_id="tok-comparator-loose",
                claim_cluster_id="event:e-comparator",
                question="Will the Fed cut rates by at least 25 bps in June 2026?",
                reference_price=0.31,
            ),
            MarketFeature(
                market_id="m-comparator-strict",
                token_id="tok-comparator-strict",
                claim_cluster_id="event:e-comparator",
                question="Will the Fed cut rates by above 25 bps in June 2026?",
                reference_price=0.40,
            ),
        ]
    )

    rows = generate_structural_monitor_rows(features)
    by_id = {row["id"]: row for row in rows}

    assert by_id["structural_complementary_action_monitor:m-cut-overlap"]["structural_gap_bps"] == 1700.0
    assert by_id["structural_complementary_action_monitor:m-cut-overlap"]["structural_gap_peer_market_ids"] == ["m-hold-overlap"]
    assert by_id["structural_threshold_ladder_monitor:m-threshold-strict"]["structural_gap_bps"] == 1100.0
    assert by_id["structural_threshold_ladder_monitor:m-threshold-strict"]["structural_gap_peer_market_ids"] == ["m-threshold-loose"]
    assert by_id["structural_timeframe_ladder_monitor:m-time-early"]["structural_gap_bps"] == 900.0
    assert by_id["structural_timeframe_ladder_monitor:m-time-early"]["structural_gap_peer_market_ids"] == ["m-time-late"]
    assert by_id["structural_comparator_split_monitor:m-comparator-strict"]["structural_gap_bps"] == 900.0
    assert by_id["structural_comparator_split_monitor:m-comparator-strict"]["structural_gap_peer_market_ids"] == ["m-comparator-loose"]



def test_generate_structural_monitor_rows_ranks_structural_opportunities_from_dislocations() -> None:
    features = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-best",
                token_id="tok-best",
                claim_cluster_id="event:e-best",
                question="Will the Fed cut rates in June 2026?",
                reference_price=0.62,
                liquidity_score=0.8,
                volume=25000,
            ),
            MarketFeature(
                market_id="m-best-peer",
                token_id="tok-best-peer",
                claim_cluster_id="event:e-best",
                question="Will the Fed hold rates in June 2026?",
                reference_price=0.55,
                semantic_risk_blocked=True,
            ),
            MarketFeature(
                market_id="m-next",
                token_id="tok-next",
                claim_cluster_id="event:e-next",
                question="Will the Fed cut rates by at least 50 bps in June 2026?",
                reference_price=0.41,
                liquidity_score=0.6,
                volume=10000,
                semantic_risk_score=0.5,
            ),
            MarketFeature(
                market_id="m-next-peer",
                token_id="tok-next-peer",
                claim_cluster_id="event:e-next",
                question="Will the Fed cut rates by at least 25 bps in June 2026?",
                reference_price=0.32,
                semantic_risk_blocked=True,
            ),
            MarketFeature(
                market_id="m-flat",
                token_id="tok-flat",
                claim_cluster_id="event:e-flat",
                question="Will the Fed cut rates in July 2026?",
                reference_price=0.48,
                liquidity_score=0.9,
                volume=30000,
            ),
            MarketFeature(
                market_id="m-flat-peer",
                token_id="tok-flat-peer",
                claim_cluster_id="event:e-flat",
                question="Will the Fed hold rates in July 2026?",
                reference_price=0.45,
            ),
        ]
    )

    rows = generate_structural_monitor_rows(features)
    by_id = {row["id"]: row for row in rows}

    assert by_id["structural_complementary_action_monitor:m-best"]["structural_opportunity_score"] == 0.736
    assert by_id["structural_complementary_action_monitor:m-best"]["structural_opportunity_rank"] == 1
    assert by_id["structural_threshold_ladder_monitor:m-next"]["structural_opportunity_score"] == 0.2884
    assert by_id["structural_threshold_ladder_monitor:m-next"]["structural_opportunity_rank"] == 2
    assert by_id["structural_complementary_action_monitor:m-flat"]["structural_opportunity_score"] == 0.0
    assert by_id["structural_complementary_action_monitor:m-flat"]["structural_opportunity_rank"] == 0



def test_generate_structural_monitor_rows_assigns_relation_specific_interpretations_directionally() -> None:
    features = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-cut-overlap",
                token_id="tok-cut-overlap",
                claim_cluster_id="event:e-overlap",
                question="Will the Fed cut rates in June 2026?",
                reference_price=0.62,
                spread_bps=60.0,
            ),
            MarketFeature(
                market_id="m-hold-overlap",
                token_id="tok-hold-overlap",
                claim_cluster_id="event:e-overlap",
                question="Will the Fed hold rates in June 2026?",
                reference_price=0.55,
                spread_bps=40.0,
            ),
            MarketFeature(
                market_id="m-threshold-loose",
                token_id="tok-threshold-loose",
                claim_cluster_id="event:e-threshold",
                question="Will the Fed cut rates by at least 25 bps in June 2026?",
                reference_price=0.30,
                spread_bps=30.0,
            ),
            MarketFeature(
                market_id="m-threshold-strict",
                token_id="tok-threshold-strict",
                claim_cluster_id="event:e-threshold",
                question="Will the Fed cut rates by at least 50 bps in June 2026?",
                reference_price=0.41,
                spread_bps=70.0,
            ),
            MarketFeature(
                market_id="m-time-early",
                token_id="tok-time-early",
                claim_cluster_id="event:e-time",
                question="Will the Fed cut rates by June 2026?",
                reference_price=0.44,
                spread_bps=50.0,
            ),
            MarketFeature(
                market_id="m-time-late",
                token_id="tok-time-late",
                claim_cluster_id="event:e-time",
                question="Will the Fed cut rates by July 2026?",
                reference_price=0.35,
                spread_bps=25.0,
            ),
            MarketFeature(
                market_id="m-comparator-loose",
                token_id="tok-comparator-loose",
                claim_cluster_id="event:e-comparator",
                question="Will the Fed cut rates by at least 25 bps in June 2026?",
                reference_price=0.31,
                spread_bps=20.0,
            ),
            MarketFeature(
                market_id="m-comparator-strict",
                token_id="tok-comparator-strict",
                claim_cluster_id="event:e-comparator",
                question="Will the Fed cut rates by above 25 bps in June 2026?",
                reference_price=0.40,
                spread_bps=80.0,
            ),
        ]
    )

    rows = generate_structural_monitor_rows(features)
    by_id = {row["id"]: row for row in rows}

    complement_row = by_id["structural_complementary_action_monitor:m-cut-overlap"]
    strict_threshold_row = by_id["structural_threshold_ladder_monitor:m-threshold-strict"]
    loose_threshold_row = by_id["structural_threshold_ladder_monitor:m-threshold-loose"]
    strict_time_row = by_id["structural_timeframe_ladder_monitor:m-time-early"]
    loose_time_row = by_id["structural_timeframe_ladder_monitor:m-time-late"]
    strict_comparator_row = by_id["structural_comparator_split_monitor:m-comparator-strict"]
    loose_comparator_row = by_id["structural_comparator_split_monitor:m-comparator-loose"]

    assert complement_row["structural_dislocation_case"] == "complement_overround"
    assert complement_row["structural_dislocation_summary"] == "mutually exclusive pair sums above 100%"
    assert complement_row["structural_trade_template"] == ""
    assert complement_row["structural_anchor_market_ids"] == ["m-hold-overlap"]
    assert complement_row["structural_net_edge_bps"] == 1600.0
    assert strict_threshold_row["structural_dislocation_case"] == "strict_threshold_overpriced"
    assert strict_threshold_row["structural_dislocation_summary"] == "stricter threshold priced above looser threshold"
    assert strict_threshold_row["structural_gap_bps"] == 1100.0
    assert strict_threshold_row["structural_trade_template"] == "sell_strict_buy_loose_threshold"
    assert strict_threshold_row["structural_anchor_market_ids"] == ["m-threshold-loose"]
    assert strict_threshold_row["structural_net_edge_bps"] == 1000.0
    assert loose_threshold_row["structural_dislocation_case"] == ""
    assert loose_threshold_row["structural_dislocation_summary"] == ""
    assert loose_threshold_row["structural_gap_bps"] == 0.0
    assert loose_threshold_row["structural_trade_template"] == ""
    assert loose_threshold_row["structural_anchor_market_ids"] == []
    assert loose_threshold_row["structural_net_edge_bps"] == 0.0
    assert strict_time_row["structural_dislocation_case"] == "strict_timeframe_overpriced"
    assert strict_time_row["structural_dislocation_summary"] == "earlier deadline priced above later deadline"
    assert strict_time_row["structural_gap_bps"] == 900.0
    assert strict_time_row["structural_trade_template"] == "sell_strict_buy_loose_timeframe"
    assert strict_time_row["structural_anchor_market_ids"] == ["m-time-late"]
    assert strict_time_row["structural_net_edge_bps"] == 825.0
    assert loose_time_row["structural_gap_bps"] == 0.0
    assert strict_comparator_row["structural_dislocation_case"] == "strict_comparator_overpriced"
    assert strict_comparator_row["structural_dislocation_summary"] == "stricter comparator priced above looser comparator"
    assert strict_comparator_row["structural_gap_bps"] == 900.0
    assert strict_comparator_row["structural_trade_template"] == "sell_strict_buy_loose_comparator"
    assert strict_comparator_row["structural_anchor_market_ids"] == ["m-comparator-loose"]
    assert strict_comparator_row["structural_net_edge_bps"] == 800.0
    assert loose_comparator_row["structural_gap_bps"] == 0.0



def test_generate_structural_monitor_rows_uses_winning_peer_for_anchor_and_net_edge() -> None:
    features = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-cut",
                token_id="tok-cut",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates in June 2026?",
                reference_price=0.62,
                spread_bps=50.0,
            ),
            MarketFeature(
                market_id="m-hold-wider",
                token_id="tok-hold-wider",
                claim_cluster_id="event:e-fed",
                question="Will the Fed hold rates in June 2026?",
                reference_price=0.55,
                spread_bps=900.0,
            ),
            MarketFeature(
                market_id="m-hike-better-net",
                token_id="tok-hike-better-net",
                claim_cluster_id="event:e-fed",
                question="Will the Fed hike rates in June 2026?",
                reference_price=0.50,
                spread_bps=10.0,
            ),
        ]
    )

    rows = generate_structural_monitor_rows(features)
    row = next(row for row in rows if row["id"] == "structural_complementary_action_monitor:m-cut")

    assert row["claim_relation_peer_market_ids"] == ["m-hike-better-net", "m-hold-wider"]
    assert row["structural_gap_bps"] == 1200.0
    assert row["structural_anchor_market_ids"] == ["m-hike-better-net"]
    assert row["structural_gap_peer_market_ids"] == ["m-hike-better-net"]
    assert row["structural_net_edge_bps"] == 1140.0



def test_generate_structural_monitor_rows_fail_closed_on_ambiguous_time_order() -> None:
    features = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-ambiguous-no-year",
                token_id="tok-ambiguous-no-year",
                claim_cluster_id="event:e-ambiguous-time",
                question="Will the Fed cut rates by June?",
                reference_price=0.61,
            ),
            MarketFeature(
                market_id="m-ambiguous-with-year",
                token_id="tok-ambiguous-with-year",
                claim_cluster_id="event:e-ambiguous-time",
                question="Will the Fed cut rates by July 2026?",
                reference_price=0.42,
            ),
        ]
    )

    rows = generate_structural_monitor_rows(features)
    row = next(row for row in rows if row["id"] == "structural_timeframe_ladder_monitor:m-ambiguous-no-year")

    assert row["structural_gap_bps"] == 0.0
    assert row["structural_gap_peer_market_ids"] == []



def test_generate_structural_monitor_rows_scores_same_day_before_vs_by_deadlines() -> None:
    features = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-before-day",
                token_id="tok-before-day",
                claim_cluster_id="event:e-same-day",
                question="Will the Fed cut rates before July 15, 2026?",
                reference_price=0.60,
            ),
            MarketFeature(
                market_id="m-by-day",
                token_id="tok-by-day",
                claim_cluster_id="event:e-same-day",
                question="Will the Fed cut rates by July 15, 2026?",
                reference_price=0.50,
            ),
        ]
    )

    rows = generate_structural_monitor_rows(features)
    row = next(row for row in rows if row["id"] == "structural_timeframe_ladder_monitor:m-before-day")

    assert row["structural_gap_bps"] == 1000.0
    assert row["structural_gap_peer_market_ids"] == ["m-by-day"]



def test_generate_structural_monitor_rows_treats_month_end_deadline_aliases_as_equivalent() -> None:
    features = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-through-month",
                token_id="tok-through-month",
                claim_cluster_id="event:e-month-alias",
                question="Will the Fed cut rates through July 2026?",
                reference_price=0.65,
            ),
            MarketFeature(
                market_id="m-before-next-month",
                token_id="tok-before-next-month",
                claim_cluster_id="event:e-month-alias",
                question="Will the Fed cut rates before August 1, 2026?",
                reference_price=0.55,
            ),
        ]
    )

    rows = generate_structural_monitor_rows(features)
    row = next(row for row in rows if row["id"] == "structural_timeframe_ladder_monitor:m-through-month")

    assert row["structural_gap_bps"] == 0.0
    assert row["structural_gap_peer_market_ids"] == []



def test_generate_structural_monitor_rows_orders_month_end_deadlines_after_same_month_day_cutoffs() -> None:
    features = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-month-end",
                token_id="tok-month-end",
                claim_cluster_id="event:e-same-month",
                question="Will the Fed cut rates by July 2026?",
                reference_price=0.70,
            ),
            MarketFeature(
                market_id="m-day-cutoff",
                token_id="tok-day-cutoff",
                claim_cluster_id="event:e-same-month",
                question="Will the Fed cut rates before July 15, 2026?",
                reference_price=0.60,
            ),
        ]
    )

    rows = generate_structural_monitor_rows(features)
    row = next(row for row in rows if row["id"] == "structural_timeframe_ladder_monitor:m-month-end")

    assert row["structural_gap_bps"] == 0.0
    assert row["structural_gap_peer_market_ids"] == []
