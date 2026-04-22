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
